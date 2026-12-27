"""六次独立的固定脚本对照。init 登记，run --practice --slots 显式执行，report 只读复算。"""

import argparse
import json
import threading
import time
from pathlib import Path
from unittest.mock import patch

from . import adb_study as adb
from . import formal, formal_nav, pilot, round2, study, transfer
from .pilot import must
from .round2_rules import valid_exchange
from .study import _artifact, _digest, _json, _read, _timeline
from .transfer_report import sha, star_pixels

ROOT = Path("runs/fixed6")
PRIVATE = Path("data/fixed6-private")
PROTOCOL = "fixed-six-v2"
MAX_PLACEMENTS = 8
PLANS = {
    "2-2": (
        ("讯使", 7, 2, "left"),
        ("能天使", 6, 3, "right"),
        ("夜莺", 5, 2, "right"),
        ("塞雷娅", 7, 4, "down"),
        ("艾雅法拉", 6, 4, "right"),
        ("煌", 7, 3, "left"),
        ("棘刺", 6, 2, "up"),
        ("炎熔", 4, 2, "down"),
    ),
    "2-4": (
        ("讯使", 1, 3, "up"),
        ("能天使", 2, 4, "left"),
        ("夜莺", 2, 3, "left"),
        ("塞雷娅", 1, 5, "up"),
        ("艾雅法拉", 2, 5, "left"),
        ("煌", 2, 2, "right"),
        ("棘刺", 4, 5, "right"),
        ("炎熔", 5, 3, "right"),
    ),
}
SLOTS = {f"fixed-{stage.replace('-', '')}-{i}": stage for stage in PLANS for i in range(1, 4)}


def ticket(slot):
    must(slot in SLOTS, "未登记的对照局")
    stage = SLOTS[slot]
    plan = []
    for name, x, y, d in PLANS[stage]:
        legal = round2.maps.EXTRA_SITES[stage][int(name in round2.HIGH)]
        must((x, y, d) in legal and name in round2.ELIGIBLE, "固定脚本与静态格位不匹配")
        plan.append(dict(operator=name, tile=[x, y], direction=d))
    must(
        len(round2.ELIGIBLE) == 12
        and len(plan) == MAX_PLACEMENTS
        and len({p["operator"] for p in plan})
        == len({tuple(p["tile"]) for p in plan})
        == MAX_PLACEMENTS,
        "须与十二人编队、八名干员及八个不同格位一致",
    )
    return dict(
        slot=slot,
        stage=stage,
        mode="ark-fixed",
        group="fixed",
        model=None,
        reference=round2.REF,
        max_placements=MAX_PLACEMENTS,
        eligible=sorted(round2.ELIGIBLE),
        plan=plan,
    )


def schedule():
    return dict(protocol=PROTOCOL, slots={name: ticket(name) for name in SLOTS})


def initialize():
    data = schedule()
    must(not ROOT.exists() and not PRIVATE.exists(), "对照目录已使用")
    ROOT.mkdir(parents=True, exist_ok=False)
    (ROOT / "runs").mkdir()
    study._lock(ROOT / "study.json", data)
    return data


def _check_plan():
    must(study._unlock(ROOT / "study.json") == schedule(), "固定脚本与封存计划不一致")


def choose(spec, index, snap, frame_id):
    """只检查下一步。等待时不跳过，不按局势补位或替换干员。"""
    if index >= len(spec["plan"]) or not snap:
        return None
    hud, state, board = snap
    target = spec["plan"][index]
    name = target["operator"]
    cards = [c for c in state["cards"] if c["name"] == name]
    if (
        not hud.get("slots")
        or len(cards) != 1
        or cards[0]["available"] is not True
        or type(cards[0]["cost"]) is not int
        or type(hud.get("cost")) is not int
        or not 0 <= cards[0]["cost"] <= hud["cost"] == state["cost"]
        or target["tile"] in state["occupied"]
        or target["tile"] not in board["legal"].get(name, [])
        or not any(
            d["tile"] == target["tile"] and d["direction"] == target["direction"]
            for d in board["directions"]
        )
    ):
        return None
    return dict(type="deploy", frame_id=frame_id, **target)


class _Ledger:
    """仅供 Transfer 的落地回执和 Pilot 的结束计数使用，无推理入口。"""

    calls = cost_micro_cny = 0

    def __init__(self, spec):
        self.spec = spec
        self.count = 0

    def confirm(self, action):
        must(
            self.count < len(self.spec["plan"])
            and action
            == dict(type="deploy", frame_id=action["frame_id"], **self.spec["plan"][self.count]),
            "非登记动作",
        )
        self.count += 1


def _config(stage):
    cfg = round2.settings(stage)
    must(
        cfg["max_placements"] == MAX_PLACEMENTS and cfg["eligible"] == sorted(round2.ELIGIBLE),
        "固定脚本与本轮部署上限或名单不一致",
    )
    cfg.update(
        model=None,
        max_calls=0,
        model_timeout=0,
        opening=PROTOCOL,
        opening_filter=False,
        reserve_when_stable=None,
    )
    return json.loads(_json(cfg))


class Fixed(round2.Registered):
    def __init__(self, slot, config):
        # 上层三个构造函数均会初始化模型或访问凭据。此处只建立设备和记录状态。
        self.spec = ticket(slot)
        self.slot, self.stage = slot, self.spec["stage"]
        self.study, self.root, self.bin = ROOT, ROOT / "runs" / slot, PRIVATE / slot
        self.check_global()
        self.ref = round2.TEAM
        must(sha(self.ref) == self.spec["reference"], "未确认的阵容")
        self.adb = pilot.adb_path()
        must(pilot.local_serials(self.adb) == [pilot.SERIAL], "需要单开雷电")
        self.focus = pilot.foreground(self.adb, pilot.SERIAL, pilot.CN)
        must("com.u8.sdk.U8UnityContext" in self.focus, "不在客户端")
        self.model = _Ledger(self.spec)
        self.t0 = time.monotonic()
        self.actions = []
        self.number = self.finish_frames = self.missed = 0
        self.proc = self.first_result = self.primary = self.began = None
        self.battle_seen = self.speed = self.acceleration_sent = self.disabled = False
        self.autoplay = True
        self.halt, self.lock = threading.Event(), threading.Lock()
        self.root.mkdir(exist_ok=False)
        self.bin.mkdir(exist_ok=False, parents=True)
        formal.write(self.root / "ticket.json", self.spec)
        formal.write(self.root / "settings.json", config)
        pilot.Pilot.log(
            self,
            "setup",
            stage=self.stage,
            slot=slot,
            mode="ark-fixed",
            group="fixed",
            group_trial=True,
            resolution=[1280, 720],
            reference=round2.REF,
            serial=pilot.SERIAL,
            ticket_sha256=_digest(_json(self.spec)),
            settings_sha256=_digest(_json(config)),
            note="十二人可识别名单，固定八步顺序，只等待卡片和费用。未初始化模型。",
        )

    def advance(self, im):
        step = len(self.actions)
        if step >= len(self.spec["plan"]):
            self.autoplay = False
            return
        tick = self.fresh
        snap = transfer.scene(self.stage, im, self.actions, sha(self.latest))
        if not snap:
            return
        hud, state, board = snap
        action = choose(self.spec, step, snap, self.number)
        self.log(
            "fixed_step",
            frame_id=self.number,
            image=self.latest.name,
            step=step,
            hud=hud,
            state=state,
            board=board,
            action=action,
        )
        if action is None:
            return
        if not self.deploy(action, im, snap, tick):
            self.log("stale", action=action)
        if len(self.actions) >= len(self.spec["plan"]):
            self.autoplay = False


def _result(slot):
    """独立复核。保留失败和中断，不向任一轮的模型登记表插行。"""
    spec = ticket(slot)
    folder = ROOT / "runs" / slot
    must(_read(_artifact(folder, "ticket.json")) == spec, "对照局票被修改")
    settings = _read(_artifact(folder, "settings.json"))
    path = _artifact(folder, "events.jsonl")
    events = _timeline(path)
    setup, end = events[0], events[-1]
    must(
        setup["event"] == "setup"
        and setup["group_trial"] is True
        and all(setup[k] == spec[k] for k in ("stage", "slot", "group", "mode", "reference"))
        and setup["ticket_sha256"] == _digest(_json(spec))
        and setup["settings_sha256"] == _digest(_json(settings))
        and settings["model"] is None
        and settings["max_calls"] == 0
        and settings["eligible"] == spec["eligible"]
        and settings["max_placements"] == spec["max_placements"]
        and settings["opening"] == PROTOCOL
        and settings["opening_filter"] is False
        and settings["simultaneous_casualty"] is True
        and end["event"] == "end"
        and end["api_calls"] == end["api_micro"] == 0,
        "固定计划、设置或零调用证据不符",
    )
    frames = []
    confirmed = []
    exchanges = []
    last_feedback = None
    failures = set()
    start = recording = action = card = sent = hud = dest = settlement = stars = life = None
    state = "idle"
    selector = authorized = negative = battle = None
    retried = False
    outcome = "interrupted"
    actions = retries = 0
    speed = False
    for e in events[1:]:
        kind = e["event"]
        must(
            kind not in {"decision", "proposal", "manual", "takeover", "intervention"}
            and not e.get("trace"),
            "出现外部决策、接管或模型调用",
        )
        if kind == "frame":
            frames.append(adb._frame(folder, e, len(frames) + 1, set()))
        elif kind == "recording":
            must(recording is None, "重复录像")
            recording = e["video"]
        elif kind in {"battle", "view", "receipt"}:
            post = e["after"] if kind == "receipt" else e["hud"]
            if type(post.get("life")) is int:
                life = post["life"]
            if kind == "battle":
                battle = e["t_ms"]
            if kind == "receipt":
                must(
                    state == "faced"
                    and sent is None
                    and e["image"] == frames[-1]["image"]
                    and len(frames) > selector
                    and e["before"] == hud
                    and e["action"] == action,
                    "无对应操作的新回执",
                )
                if e["ok"]:
                    exchange = valid_exchange(e, last_feedback, confirmed)
                    must(
                        e["ok"] is True
                        and e["located"] is True
                        and e["absent"] is True
                        and (post["slots"] == hud["slots"] - 1 or exchange),
                        "落地证据不全",
                    )
                    if exchange:
                        exchanges.append(
                            dict(
                                departed=e["exchange"]["departed"],
                                placed=action,
                                feedback=[last_feedback["image"], e["image"]],
                            )
                        )
                    confirmed.append(action)
                    state = "idle"
                    action = None
                else:
                    last_feedback = e
                    negative = len(frames)
        elif kind == "fixed_step":
            must(
                start is not None
                and state == "idle"
                and len(confirmed) == e["step"] < len(spec["plan"])
                and e["frame_id"] == len(frames)
                and e["image"] == frames[-1]["image"]
                and e["board"]["frame_sha256"] == frames[-1]["sha256"],
                "固定步骤未绑定原图",
            )
            snap = (e["hud"], e["state"], e["board"])
            action = choose(spec, len(confirmed), snap, len(frames))
            must(action == e["action"], "改序或条件不符")
            if action:
                card = next(c for c in e["state"]["cards"] if c["name"] == action["operator"])
                hud = e["hud"]
                state = "proposed"
        elif kind == "authorized":
            fresh = e["hud"]
            must(
                state == "proposed"
                and e["image"] == frames[-1]["image"]
                and len(frames) > action["frame_id"]
                and e["action"] == action
                and fresh["cost"] >= hud["cost"] >= card["cost"]
                and fresh["slots"] == hud["slots"]
                and fresh["life"] == hud["life"],
                "复读未通过",
            )
            hud = fresh
            authorized = len(frames)
            state = "authorized"
        elif kind == "geometry" and e["aligned"]:
            must(state == "placed" and sent is None and len(frames) > authorized, "缺少放置")
            adb._retry_geometry(e, dest)
            selector = len(frames)
            state = "aligned"
        elif kind == "direction_retry":
            must(
                state == "faced"
                and not retried
                and negative
                and negative < len(frames)
                and e["action"] == action
                and e["image"] == frames[-1]["image"]
                and e["image"].endswith("-retry.png"),
                "不合规的重试",
            )
            adb._retry_geometry(e["geometry"], dest)
            selector = len(frames)
            retried = True
            retries += 1
            state = "aligned"
        elif kind == "dispatch":
            must(sent is None and recording and e["frame"] == frames[-1]["image"], "输入缺少新鲜图")
            sent = e
            reason, params = e["reason"], e["params"]
            if e["kind"] == "tap":
                if reason == "one_practice":
                    must(
                        start is None
                        and params == [1102, 513]
                        and e["frame"].endswith("-formation.png"),
                        "非法启动",
                    )
                    start = e["t_ms"]
                else:
                    must(
                        reason == "speed"
                        and params == [1115, 49]
                        and not speed
                        and state == "idle"
                        and e["frame"].endswith("-speed.png")
                        and battle is not None
                        and e["t_ms"] - battle >= 37000,
                        "非法倍速",
                    )
                    speed = True
            else:
                must(action and e["kind"] == "swipe", "未登记的触控")
                if state == "authorized":
                    dest = list(
                        round2.maps.center(
                            spec["stage"],
                            *action["tile"],
                            side=True,
                            high=action["operator"] in round2.HIGH,
                        )
                    )
                    must(
                        len(frames) == authorized
                        and reason == "place-" + action["operator"]
                        and params[:4] == card["center"] + dest
                        and params[4] >= 1550,
                        "放置偏离脚本",
                    )
                    state = "placed"
                    actions += 1
                    retried = False
                    negative = None
                else:
                    x, y = dest
                    dx, dy = pilot.FACING[action["direction"]]
                    must(
                        state == "aligned"
                        and selector == len(frames)
                        and reason == "direction-" + action["direction"]
                        and params == [x, y, x + dx, y + dy, 950 if retried else 780],
                        "选向偏离脚本",
                    )
                    last_feedback = None
                    state = "faced"
        elif kind == "returned":
            must(sent and all(sent[k] == e[k] for k in ("kind", "reason")), "触控返回错位")
            sent = None
        elif kind == "stale":
            must(state in ("proposed", "placed") and e["action"] == action, "过期记录错位")
            state = "idle"
            action = None
        elif kind in ("input_stop", "guard_stop", "abort", "timeout", "no_placement"):
            failures.add(kind)
        elif kind == "failed":
            must(not settlement and frames[-1]["image"].endswith("-failure.png"), "缺少失败图")
            outcome, settlement = "loss", frames[-1]["image"]
        elif kind == "settlement":
            must(
                not settlement
                and e["count"] == 2
                and len(frames) >= 2
                and all(f["image"].endswith("-settlement.png") for f in frames[-2:]),
                "缺少双帧结算",
            )
            visible = [star_pixels(folder / f["image"])["visible"] for f in frames[-2:]]
            if visible[-1] == 3 or visible[-1] in (1, 2) and visible[0] == visible[-1]:
                stars = visible[-1]
            outcome, settlement = "win", frames[-1]["image"]
    must(
        start is not None and recording == end["video"] and confirmed == end["dispatched"],
        "启动、录像或落地序列不符",
    )
    if sent or state != "idle":
        failures.add("last_action_unverified")
    source = _read(_artifact(folder, "recording.json"))["source_sha256"]
    must(adb._hash(source), "录像摘要无效")
    return dict(
        slot=slot,
        stage=spec["stage"],
        mode=spec["mode"],
        group="fixed",
        started=True,
        manual=False,
        outcome=outcome,
        stars=stars,
        life=life,
        confirmed=len(confirmed),
        actions=actions,
        retries=retries,
        exchanges=exchanges,
        dispatched=confirmed,
        failures=sorted(failures),
        calls=0,
        cost_micro_cny=0,
        duration_ms=end["t_ms"] - start,
        settlement=settlement,
        events="events.jsonl",
        events_sha256=sha(path),
        source_sha256=source,
        settings_sha256=setup["settings_sha256"],
        ticket_sha256=setup["ticket_sha256"],
        video="trial.mp4",
    )


def finalize(slot):
    _check_plan()
    row = _result(slot)
    formal.write(ROOT / "runs" / slot / "result.json", row)
    return row


def report():
    _check_plan()
    rows = []
    missing = []
    seen = set()
    for slot in SLOTS:
        folder = ROOT / "runs" / slot
        if not (folder / "result.json").exists():
            missing.append(slot)
            continue
        row = _result(slot)
        must(row == _read(_artifact(folder, "result.json")), "固定脚本复算不一致")
        must(row["source_sha256"] not in seen, "录屏重复")
        seen.add(row["source_sha256"])
        row["media"] = adb.media_status(folder, row)
        if row["media"] == "ready":
            for clip in _read(folder / "video.json")["clips"]:
                must(sha(folder / clip["filename"]) == clip["sha256"], "输出录像摘要不符")
        rows.append(row)
    groups = []
    for stage in PLANS:
        subset = [r for r in rows if r["stage"] == stage]
        groups.append(
            dict(
                stage=stage,
                started=len(subset),
                wins=sum(r["outcome"] == "win" for r in subset),
                three_stars=sum(r["stars"] == 3 for r in subset),
                interrupted=sum(r["outcome"] == "interrupted" for r in subset),
            )
        )
    return dict(protocol=PROTOCOL, missing=missing, groups=groups, calls=0, rows=rows)


def run(slots):
    _check_plan()
    must(slots and len(slots) == len(set(slots)) and set(slots) <= SLOTS.keys(), "无效或重复局号")
    with (
        round2.profile(),
        patch.object(formal_nav, "ROOT", ROOT),
        patch.object(transfer, "scene", round2.original_scene),
    ):
        for slot in slots:
            stage = SLOTS[slot]
            must(
                not (ROOT / "runs" / slot).exists() and not (PRIVATE / slot).exists(), "局号已使用"
            )
            cfg = _config(stage)
            for path in (ROOT / "runs").glob("*/settings.json"):
                old = _read(path)
                study._same_settings(old, cfg, old["profile"]["stage"] == stage)
            formal_nav.Navigator().prepare(stage)
            trial = Fixed(slot, cfg)
            try:
                trial.run()
            except Exception as exc:
                trial.log("abort", error=type(exc).__name__)
                raise
            finally:
                trial.finish()
            row = finalize(slot)
            print("finished", slot, row["outcome"], row["stars"], row["confirmed"], flush=True)
            if row["outcome"] == "interrupted":
                break


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    commands.add_parser("init")
    task = commands.add_parser("run")
    task.add_argument("--practice", action="store_true", required=True)
    task.add_argument("--slots", nargs="+", choices=SLOTS, required=True)
    commands.add_parser("finalize").add_argument("slot", choices=SLOTS)
    commands.add_parser("report").add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.mode == "run":
        run(args.slots)
        return
    if args.mode == "init":
        result = initialize()
    elif args.mode == "finalize":
        result = finalize(args.slot)
    else:
        result = report()
        if args.out:
            formal.write(args.out, result)
    print(_json(result))


if __name__ == "__main__":
    main()
