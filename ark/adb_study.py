"""Android ADB 实机登记。按日志复算，不读取设备、调用模型或模拟 Windows 鼠标记录。"""

import json
import math
import re
from pathlib import Path

from .study import (
    _artifact,
    _check,
    _digest,
    _json,
    _read,
    _timeline,
    _unlock,
    check_settings,
    ticket,
)
from .transfer_report import sha, star_pixels

# 隐私例外固定到已经复核的单份日志，其他中断或其他同名局均不可继承。
_PRIVATE_TAIL = ("E1-E1", "fd3d7392c66621e290076480f96588953fc1561e1a55ab508b5d7d4ffa60635c")
_OMISSIONS = "privacy-omissions.json"


def _identity(root, slot):
    root = Path(root)
    plan = _unlock(root / "study.json")
    _check(plan.get("backend") == "adb" and slot in plan["slots"], "不是已登记的 ADB 实验槽位")
    folder = root / "runs" / slot
    _check(
        folder.is_dir() and folder.resolve().parent == (root / "runs").resolve(),
        "槽位目录缺失或越界",
    )
    return folder, ticket(root, slot)


def _write(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(_json(data))


def _hash(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def _settings(config, expected):
    _check(config.get("transport", "Android input") == "Android input", "配置不是 ADB 实验")
    retries = config.get("direction_retries", 0)
    _check(type(retries) is int and retries in (0, 1), "选向重试次数只允许整数 0 或 1")
    if "profile" in config:
        _check(
            config["profile"]["stage"] == expected["stage"]
            and config["profile_sha256"]
            == _digest(json.dumps(config["profile"], ensure_ascii=False)),
            "实战地图与配置摘要不一致",
        )
    _check(config["model"] == expected["model"] == "deepseek-flash", "模型未登记")
    for k in ("max_calls", "max_seconds", "max_age_ms", "model_timeout", "max_recovery", "drag_px"):
        v = config.get(k)
        _check(
            type(v) in (int, float)
            and math.isfinite(v)
            and (v >= 0 if k == "max_recovery" else v > 0),
            f"实验条件无效 {k}",
        )
    for k in ("reference_sha256", "profile_sha256"):
        _check(_hash(config.get(k)), f"实验摘要无效 {k}")
    _check(config.get("calibration"), "未登记标定信息")


def register(root, slot, settings):
    """在本局目录新建后、开始演习前登记一次。返回设定的完整局票。"""
    folder, expected = _identity(root, slot)
    # 将调用方的元组等表示统一为磁盘 JSON，避免同关后续局把列表与元组误判为设置漂移。
    config = json.loads(_json(settings))
    config.setdefault("model", expected["model"])
    _settings(config, expected)
    check_settings(root, slot, config)
    _check(
        not any((folder / n).exists() for n in ("settings.json", "ticket.json", "result.json")),
        "该局已登记",
    )
    _write(folder / "ticket.json", expected)
    _write(folder / "settings.json", config)
    return expected


def _trace(trace, obs, ticket, success):
    group = ticket["group"]
    hashes = {
        role: ticket[k] for role, k in (("spatial", "p_hash"), ("resource", "e_hash")) if ticket[k]
    }
    _check(
        trace["group"] == group
        and trace["model"] == ticket["model"]
        and trace["skills"] == hashes
        and trace["frame_id"] == obs["frame_id"],
        "模型或规则版本与局票不一致",
    )
    roles = {"A": {"opening"}, "B": {"single"}}.get(group, {"spatial", "resource"})
    n = trace["calls"]
    actual = set(trace["roles"])
    if not n:
        _check(
            not actual
            and not trace["cost_micro_cny"]
            and (group == "A" or trace.get("reason") == "no_actionable_card"),
            "无调用但返回了模型决策",
        )
        return 0
    _check(
        n == len(roles)
        and actual <= roles
        and (not success or actual == roles)
        and trace["image_sha256"] == obs["board"]["frame_sha256"],
        "角色数量或图像绑定不符",
    )
    amount = 0
    for role in trace["roles"].values():
        usage = role["usage"]
        _check(
            usage["model"] == ticket["model"]
            and all(
                type(usage[k]) is int and usage[k] >= 0
                for k in ("prompt_tokens", "completion_tokens", "cost_micro_cny", "elapsed_ms")
            )
            and usage["prompt_tokens"] > 0
            and usage["cost_micro_cny"]
            == usage["prompt_tokens"] * 2 + usage["completion_tokens"] * 8,
            "模型回执用量不符",
        )
        amount += usage["cost_micro_cny"]
        if success:
            _check(role["answer"]["frame_id"] == obs["frame_id"], "模型过期回复")
    _check(amount == trace["cost_micro_cny"], "单次决策计费不符")
    return amount


def _tail_manifest(events, log_hash, row):
    kinds = [e["event"] for e in events]
    _check(
        (row["slot"], log_hash) == _PRIVATE_TAIL
        and row["events_sha256"] == log_hash
        and row["outcome"] == "interrupted"
        and row["settlement"] is None
        and row["stars"] is None
        and events[0]["slot"] == row["slot"]
        and not {"failed", "settlement"}.intersection(kinds)
        and kinds.count("result_title") == kinds.count("abort") == kinds.count("end") == 1
        and kinds[-2:] == ["abort", "end"],
        "未登记的隐私省略或中断证据不符",
    )
    title = kinds.index("result_title")
    tail = events[title + 1 : -2]
    _check(
        tail and kinds[title + 1 : -2] == ["frame", "transition"] * (len(tail) // 2),
        "中断尾段包含非过场事件",
    )
    omitted = []
    for e in tail[::2]:
        _check(
            re.fullmatch(r"\d{3,}-transition\.png", e["image"]) and _hash(e["sha256"]),
            "仅允许省略标题后的过场图",
        )
        omitted.append(dict(image=e["image"], sha256=e["sha256"]))
    return dict(
        version=1,
        slot=row["slot"],
        events_sha256=log_hash,
        outcome="interrupted",
        reason="隐私保护。结算标题后未获得连续结算确认，终止前的过场截图不随导出包分发。",
        omitted=omitted,
    )


def privacy_manifest(root, slot):
    """仅从完整原始记录生成导出清单，不删除图片，不重写日志或正式结果。"""
    folder, expected = _identity(root, slot)
    row = checked_row(folder, expected)
    log = _artifact(folder, "events.jsonl")
    manifest = _tail_manifest(_timeline(log), sha(log), row)
    _check(
        all((folder / f["image"]).is_file() for f in manifest["omitted"]), "须从完整原局生成清单"
    )
    return manifest


def _frame(folder, event, fid, omissions):
    name = event["image"]
    _check(
        re.fullmatch(r"\d{3,}-[a-z0-9-]+\.png", name) and int(name.split("-")[0]) == fid, "帧号错误"
    )
    _check("_privacy_omitted" not in event, "日志含保留标记")
    candidate = folder / name
    if name in omissions and not candidate.exists() and not candidate.is_symlink():
        return dict(event, _privacy_omitted=True)
    path = _artifact(folder, name, ".png")
    _check(sha(path) == event["sha256"], "截图 SHA 不符 " + name)
    with path.open("rb") as stream:
        header = stream.read(24)
    size = (400, 346) if name.endswith("-settlement.png") else (1280, 720)
    _check(
        header[:8] == b"\x89PNG\r\n\x1a\n"
        and tuple(int.from_bytes(header[i : i + 4], "big") for i in (16, 20)) == size,
        "截图尺寸不符",
    )
    return event


def _joint_action(obs, trace):
    """按实战的朝向过滤与双角色仲裁复算，防止只取 P 提案、忽略 E 要求的等待或预留。"""
    from agents.coordinator import choose
    from agents.roles import Economy, Spatial

    roles = trace["roles"]
    board = obs["board"]
    spatial = Spatial.model_validate(roles["spatial"]["answer"])
    resource = Economy.model_validate(roles["resource"]["answer"])
    spatial.candidates = [
        c
        for c in spatial.candidates
        if any(d["tile"] == c.tile and d["direction"] == c.direction for d in board["directions"])
    ]
    action, _ = choose(obs["state"], board["legal"], spatial, resource)
    return dict(action, frame_id=obs["frame_id"])


def _retry_geometry(geometry, dest):
    """重试只允许向同一目标补发同向触控。若日志含测得的框心，同时复算其偏差。"""
    _check(
        geometry.get("aligned") is True
        and geometry.get("requested") == dest
        and all(type(geometry.get(k)) in (int, float) for k in ("offset_px", "limit_px"))
        and 0 <= geometry["offset_px"] <= geometry["limit_px"] <= 32,
        "重试选向框与原落点不符或偏差超限",
    )
    if "midpoint" in geometry:
        midpoint = geometry["midpoint"]
        _check(
            isinstance(midpoint, list)
            and len(midpoint) == 2
            and all(type(n) in (int, float) for n in midpoint)
            and math.dist(midpoint, dest) <= geometry["limit_px"]
            and round(math.dist(midpoint, dest), 3) == geometry["offset_px"],
            "重试选向框心偏差与记录不符",
        )


def _derive(folder, expected):
    config = _read(_artifact(folder, "settings.json"))
    _settings(config, expected)
    _check(_read(_artifact(folder, "ticket.json")) == expected, "实战局票快照不符")
    events_path = _artifact(folder, "events.jsonl")
    events = _timeline(events_path)
    setup = events[0]
    _check(
        setup["event"] == "setup"
        and setup["mode"] == "ark-adb"
        and setup["group_trial"] is True
        and setup["resolution"] == [1280, 720]
        and setup["reference"] == config["reference_sha256"]
        and all(setup[k] == expected[k] for k in ("stage", "slot", "group")),
        "非登记 ADB 实验",
    )
    _check(not (folder / "intervention.json").exists(), "存在额外干预，不可作为自动实验导入")
    omissions = set()
    if (folder / _OMISSIONS).exists():
        result = _read(_artifact(folder, "result.json"))
        manifest = _tail_manifest(events, sha(events_path), result)
        _check(_read(_artifact(folder, _OMISSIONS)) == manifest, "隐私省略清单与原日志不符")
        omissions = {entry["image"] for entry in manifest["omitted"]}
    frames = []
    confirmed = []
    failed = set()
    chain = []
    pending = obs = plan = sent = frame = start = settlement = recording = None
    counter = calls = amount = invalid = unknown = 0
    initial = {}
    last_hud = {}
    outcome = "interrupted"
    manual = False
    speed_changed = False
    battle_start = None
    speed_probe = None
    stars = None
    for index, e in enumerate(events[1:], 1):
        kind = e["event"]
        if kind == "recording":
            _check(recording is None, "录像开始重复")
            recording = e
        elif kind == "frame":
            frame = _frame(folder, e, len(frames) + 1, omissions)
            frames.append(frame)
        elif kind in ("battle", "view", "receipt"):
            hud = e["after"] if kind == "receipt" else e["hud"]
            if kind == "battle":
                initial = hud
                battle_start = e["t_ms"]
            for key in ("life", "kills", "total"):
                if type(hud.get(key)) is int and hud[key] >= 0:
                    last_hud[key] = (hud[key], frame["image"])
            if kind == "receipt":
                _check(
                    pending
                    and pending["phase"] == "faced"
                    and sent is None
                    and e["image"] == frame["image"]
                    and e["action"] == pending["action"]
                    and e["before"] == pending["authorized_hud"]
                    and len(frames) > pending.get("retry_frame", pending["selector_frame"]),
                    "回执没有对应的完整操作",
                )
                if e["ok"]:
                    from ark.round2_rules import valid_exchange

                    exchange = config.get("simultaneous_casualty") is True and valid_exchange(
                        e, pending.get("last_feedback"), confirmed
                    )
                    _check(
                        e["ok"] is True
                        and e["located"] is True
                        and e["absent"] is True
                        and (e["before"]["slots"] == hud["slots"] + 1 or exchange),
                        "成功回执证据不全",
                    )
                    confirmed.append(e["action"])
                    pending.update(phase="confirmed", after_frame=len(frames), t_ms=e["t_ms"])
                    chain.append(pending)
                    if plan is not None:
                        plan.pop(0)
                    pending = None
                elif e["ok"] is False and config.get("direction_retries") == 1:
                    pending["last_feedback"] = e
                    pending["failed_receipt_frame"] = len(frames)
        elif kind == "observation":
            _check(
                start is not None
                and pending is None
                and obs is None
                and e["frame_id"] == len(frames)
                and e["image"] == frame["image"]
                and e["state"]["cost"] == e["hud"]["cost"]
                and e["board"]["frame_sha256"] == frame["sha256"],
                "观察帧未绑定",
            )
            obs = e
        elif kind == "decision" or (kind == "input_stop" and e.get("trace", {}).get("calls")):
            ok = kind == "decision"
            tr = e["trace"]
            _check(obs and obs["image"] == frame["image"], "缺少同帧观察")
            amount += _trace(tr, obs, expected, ok)
            calls += tr["calls"]
            unknown += tr["calls"] - len(tr["roles"])
            if not ok:
                failed.add("latency" if tr.get("error") == "timeout" else "model")
                obs = None
                continue
            a = e["action"]
            _check(
                e["image"] == obs["image"]
                and tr["ok"] is True
                and a == tr["action"]
                and a["frame_id"] == len(frames),
                "决策与输入图不一致",
            )
            if expected["group"] == "A" and tr["calls"]:
                _check(plan is None, "A 组不能重复规划")
                plan = list(tr["roles"]["opening"]["answer"]["candidates"])
                if config.get("opening_filter") is True:
                    from ark.round2_rules import legal_opening

                    plan = legal_opening(plan, obs["state"], obs["board"])
            if expected["group"] in "CDEF" and tr["calls"]:
                _check(a == _joint_action(obs, tr), "双角色仲裁复算不符")
            _check(a["type"] in ("deploy", "wait"), "未知模型动作")
            if a["type"] == "deploy":
                choice = {k: a[k] for k in ("operator", "tile", "direction")}
                if expected["group"] == "A":
                    _check(plan and choice == plan[0], "开局计划与后续动作不符")
                else:
                    name = "single" if expected["group"] == "B" else "spatial"
                    _check(
                        choice in tr["roles"][name]["answer"]["candidates"], "动作不在模型提案内"
                    )
                _check(
                    a["tile"] in obs["board"]["legal"][a["operator"]]
                    and any(
                        d["tile"] == a["tile"] and d["direction"] == a["direction"]
                        for d in obs["board"]["directions"]
                    ),
                    "部署格或朝向未经批准",
                )
                pending = dict(
                    action=a,
                    model_frame=len(frames),
                    decision_hud=obs["hud"],
                    hand=next(
                        (c for c in obs["state"]["cards"] if c["name"] == a["operator"]), None
                    ),
                    calls=tr["calls"],
                    input_sha256=frame["sha256"],
                    phase="proposed",
                )
            obs = None
        elif kind == "authorized":
            _check(
                pending
                and pending["phase"] == "proposed"
                and e["action"] == pending["action"]
                and e["image"] == frame["image"]
                and len(frames) > pending["model_frame"],
                "授权缺少新的复查帧",
            )
            card, old, fresh = pending["hand"], pending["decision_hud"], e["hud"]
            _check(
                card
                and card["available"] is True
                and old["cost"] >= card["cost"]
                and fresh["cost"] >= old["cost"]
                and fresh["slots"] == old["slots"]
                and fresh["life"] == old["life"],
                "复核帧的费用、部署数或耐久不符",
            )
            pending.update(phase="authorized", fresh_frame=len(frames), authorized_hud=fresh)
        elif kind == "speed_check":
            speed_probe = e
        elif kind == "direction_retry":
            _check(
                config.get("direction_retries") == 1
                and pending
                and pending["phase"] == "faced"
                and sent is None
                and "retry_frame" not in pending
                and 0 < pending.get("failed_receipt_frame", 0) < len(frames)
                and e.get("action") == pending["action"]
                and e.get("image") == frame["image"]
                and frame["image"].endswith("-retry.png")
                and events[index - 1]["event"] == "frame",
                "选向重试缺少许可、失败回执或独立复核帧",
            )
            _retry_geometry(pending["original_geometry"], pending["dest"])
            _retry_geometry(e["geometry"], pending["dest"])
            follow = events[index + 1 : index + 5]
            _check(
                [x["event"] for x in follow] == ["dispatch", "returned", "frame", "receipt"]
                and follow[0]["kind"] == "swipe"
                and follow[0]["reason"] == "direction-" + pending["action"]["direction"]
                and len(follow[0]["params"]) == 5
                and follow[0]["params"][:4] == pending["first_direction"][:4]
                and type(follow[0]["params"][4]) is int
                and follow[0]["params"][4] > 0,
                "选向重试须原位同向补发并在新帧复核回执",
            )
            pending.update(phase="aligned", retry_frame=len(frames))
            failed.add("execution")
        elif kind == "dispatch":
            _check(
                sent is None and e["frame"] == frame["image"] and recording is not None,
                "手势没有新鲜截图或录像",
            )
            sent = e
            reason = e["reason"]
            if e["kind"] == "tap":
                _check(reason in ("one_practice", "speed"), "未知点击")
                if reason == "one_practice":
                    _check(
                        start is None
                        and e["params"] == [1102, 513]
                        and frame["image"].endswith("-formation.png"),
                        "启动坐标、编队页或次数不符",
                    )
                    start = e["t_ms"]
                else:
                    _check(
                        start is not None
                        and initial
                        and not speed_changed
                        and (
                            (not calls and "speed_after_battle_ms" not in config)
                            or (
                                config.get("speed_after_battle_ms") in (25000, 37000)
                                and config["calibration"] == "round2-720p-v1-" + expected["stage"]
                                and battle_start is not None
                                and pending is None
                                and obs is None
                                and speed_probe is not None
                                and speed_probe["measured"] == 1
                                and speed_probe["image"] == frame["image"]
                                and frame["image"].endswith("-speed.png")
                                and speed_probe["t_ms"] - battle_start
                                >= config["speed_after_battle_ms"]
                                and 0 <= e["t_ms"] - speed_probe["t_ms"] < 3000
                            )
                        )
                        and e["params"] == [1115, 49],
                        "倍速切换时机、坐标或次数不符",
                    )
                    speed_changed = True
            else:
                _check(e["kind"] == "swipe" and pending, "无提案拖动")
                action = pending["action"]
                if reason == "place-" + action["operator"]:
                    _check(
                        pending["phase"] == "authorized"
                        and pending["fresh_frame"] == len(frames)
                        and e["params"][:2] == pending["hand"]["center"],
                        "未经复读授权",
                    )
                    counter += 1
                    pending.update(phase="placed", action_id=counter, dest=e["params"][2:4])
                else:
                    dx, dy = {"up": (0, -1), "right": (1, 0), "down": (0, 1), "left": (-1, 0)}[
                        action["direction"]
                    ]
                    x, y = pending["dest"]
                    _check(
                        reason == "direction-" + action["direction"]
                        and pending["phase"] == "aligned"
                        and pending.get("retry_frame", pending["selector_frame"]) == len(frames)
                        and e["params"][:2] == pending["dest"]
                        and e["params"][2:4]
                        == [x + dx * config["drag_px"], y + dy * config["drag_px"]],
                        "缺少选向对齐证据",
                    )
                    if config.get("direction_retries") == 1:
                        pending.setdefault("first_direction", e["params"])
                    pending["phase"] = "faced"
        elif kind == "returned":
            _check(sent and all(e[k] == sent[k] for k in ("kind", "reason")), "手势返回与发送不符")
            sent = None
        elif kind == "geometry" and e["aligned"]:
            _check(
                pending
                and pending["phase"] == "placed"
                and len(frames) > pending["fresh_frame"]
                and sent is None
                and e["requested"] == pending["dest"]
                and 0 <= e["offset_px"] <= e["limit_px"],
                "选向框缺少对应部署",
            )
            pending.update(phase="aligned", selector_frame=len(frames))
            if config.get("direction_retries") == 1:
                pending["original_geometry"] = e
        elif kind == "stale":
            _check(pending and e["action"] == pending["action"], "失效提案不匹配")
            invalid += 1
            pending = None
        elif kind in ("input_stop", "guard_stop", "rejected", "no_placement", "abort"):
            failed.add("execution")
        elif kind == "timeout":
            failed.add("timeout")
        elif kind in ("manual", "intervention", "takeover"):
            manual = True
        elif kind == "failed":
            _check(settlement is None and frame["image"].endswith("-failure.png"), "缺少失败截图")
            outcome, settlement = "loss", frame["image"]
        elif kind == "settlement":
            _check(
                settlement is None
                and e["count"] == 2
                and len(frames) >= 2
                and all(f["image"].endswith("-settlement.png") for f in frames[-2:]),
                "缺少连续结算裁剪",
            )
            visible = [star_pixels(folder / f["image"])["visible"] for f in frames[-2:]]
            if visible[-1] == 3 or visible[-1] in (1, 2) and visible[0] == visible[-1]:
                stars = visible[-1]
            outcome, settlement = "win", frame["image"]

    end = events[-1]
    _check(
        end["event"] == "end"
        and end["dispatched"] == confirmed
        and end["api_calls"] == calls
        and end["api_micro"] == amount
        and calls <= config["max_calls"],
        "结束统计或用量不一致",
    )
    _check(start is not None and recording is not None, "缺少实际启动或录屏记录")
    source = _read(_artifact(folder, "recording.json"))["source_sha256"]
    _check(_hash(source), "缺少录屏原始摘要")
    if pending or sent:
        failed.add("last_action_unverified")
        invalid += 1
    if outcome == "interrupted":
        failed.add("interrupted")
    stats = {k: last_hud.get(k, (None, None))[0] for k in ("life", "kills", "total")}
    life = stats["life"]
    maximum = initial.get("life")
    total = stats["total"]
    kills = stats["kills"]
    if not maximum or life is not None and life > maximum:
        life = maximum = None
    if not total or kills is not None and kills > total:
        kills = total = None
    row = {k: v for k, v in expected.items() if not k.endswith("_text")}
    row.update(
        run_id=expected["slot"],
        mode="ark-adb",
        started=True,
        manual=manual,
        outcome=outcome,
        life=life,
        max_life=maximum,
        kills=kills,
        total_enemies=total,
        hud_sources={k: v[1] for k, v in last_hud.items()},
        stars=stars,
        first_deploy_ok=bool(chain and chain[0]["action_id"] == 1),
        calls=calls,
        actions=counter,
        confirmed=len(confirmed),
        invalid=invalid,
        duration_ms=end["t_ms"] - start,
        cost_micro_cny=amount,
        unknown_usage=unknown,
        failures=sorted(failed),
        events="events.jsonl",
        events_sha256=sha(events_path),
        settlement=settlement,
        video="trial.mp4",
        source_sha256=source,
        settings_sha256=_digest(_json(config)),
    )
    return row, chain, frames


def finalize(root, slot):
    folder, expected = _identity(root, slot)
    row, _, _ = _derive(folder, expected)
    _write(folder / "result.json", row)
    return row


def checked_row(folder, expected):
    saved = _read(_artifact(folder, "result.json"))
    row, _, _ = _derive(folder, expected)
    _check(_json(saved) == _json(row), "ADB 结果与事件复算不符")
    return row


def eligible(root, group):
    """列出首代可复查决策图片，绝不读取留出关或替研究者撰写失误判断。"""
    from .study import _context, _scores

    root = Path(root)
    doc = _unlock(root / "study.json")
    _check(doc.get("backend") == "adb" and group in ("E", "F"), "只支持 ADB 首代训练")
    _scores(root, doc, group, 1)
    result = []
    for slot, spec in doc["slots"].items():
        if (spec["group"], spec["phase"], spec["generation"]) != (group, "train", 1):
            continue
        records = _timeline(_artifact(root / "runs" / slot, "events.jsonl"))
        for event in records:
            if event["event"] != "decision" or event["trace"]["calls"] <= 0:
                continue
            for axis in [spec["axis"]] if spec["axis"] else ["P", "E"]:
                try:
                    _, ctx = _context(root, doc, axis, slot, event["image"], "仅检查证据资格")
                except ValueError:
                    continue
                result.append(
                    {
                        k: ctx[k]
                        for k in (
                            "slot",
                            "axis",
                            "parent",
                            "observed_skill",
                            "frame",
                            "frame_id",
                            "t_ms",
                            "outcome",
                            "life",
                            "kills",
                        )
                    }
                )
    return result


def media_status(folder, row):
    """转码可以晚于结算。状态仅附加到报告，避免改变已排名一代的摘要。"""
    _check(_hash(row["source_sha256"]), "录屏摘要缺失")
    # formal_video 最后才发布清单，避免把刚写入的主片误计作完整录像。
    if not (folder / "video.json").exists():
        return "pending"
    _manifest(folder, row)
    return "ready"


def _manifest(folder, row):
    from . import partial_record

    meta = _read(_artifact(folder, "video.json"))
    _check(
        meta["group_trial"] is True
        and all(meta[k] == row[k] for k in ("slot", "stage", "group", "mode", "events_sha256")),
        "转码与局号或事件摘要不符",
    )
    layout = meta["video"]
    private = (row["slot"], row["events_sha256"]) == _PRIVATE_TAIL
    _check(
        layout["size"] == [1280, 720]
        and layout["retained_xywh"] == ([0, 0, 0, 0] if private else [0, 46, 400, 346])
        and meta.get("privacy_abort", False) is private
        and layout["audio_streams"] == 0
        and layout["source_metadata_removed"] is True,
        "转码脱敏参数不符",
    )
    clips = meta["clips"]
    _check(
        [c["filename"] for c in clips] in (["trial.mp4"], ["trial.mp4", "continuation.mp4"])
        and clips[0]["source_sha256"] == row["source_sha256"],
        "转码来源不符",
    )
    if private:
        clip = clips[0]
        _check(
            row["outcome"] == "interrupted"
            and row["settlement"] is None
            and len(clips) == 1
            and meta["terminal"] == "battle"
            and meta["log_outcomes"] == ["abort", "result_title"]
            and meta["covers_formation_to_result"] is False
            and meta["stable_badges"] is None
            and clip.get("full_black") is True
            and clip.get("peak_bgr_outside_crop") == 0
            and clip["cutoff_s"] is not None
            and clip["cutoff_s"] + 1 <= clip["last_hud_s"] + 1e-6,
            "中断录像缺少尾段全黑遮罩证据",
        )
    expected = {"win": "settlement", "loss": "failed"}.get(row["outcome"])
    recovered = row["events_sha256"] == partial_record.EVENTS
    if recovered:
        partial_record.verify_partial(row, meta, folder)
    else:
        _check(
            "recovery" not in meta and all("timebase_reconstructed" not in c for c in clips),
            "未登记的时间轴重建",
        )
    _check(
        clips[-1]["terminal"] == meta["terminal"]
        and (
            not expected
            or (meta["terminal"] == expected and meta["covers_formation_to_result"] is True)
        ),
        "录像与日志的结算状态不符",
    )
    for clip in clips:
        path = _artifact(folder, clip["filename"], ".mp4")
        _check(
            (recovered or clip["frames_and_pts_checked_against_source"] is True)
            and _hash(clip["sha256"])
            and _hash(clip["source_sha256"])
            and path.stat().st_size == clip["bytes"] > 0,
            "转码附件不完整",
        )
        cutoff = clip["cutoff_s"]
        if cutoff is None:
            _check(
                clip["terminal"] in ("battle", "failed") and clip["masked_frames"] == 0,
                "结算缺少遮罩",
            )
        else:
            _check(
                0 <= cutoff <= clip["last_pts_s"]
                and clip["mask_checked"] is True
                and 0 <= clip["peak_bgr_outside_crop"] <= 8
                and 0 < clip["masked_frames"] <= clip["frames"],
                "遮罩记录不完整",
            )
    if len(clips) == 2:
        sync = meta["synchronization"]
        _check(
            meta["source_backup_present"] is True
            and len(sync["pairs"]) >= 2
            and 0
            < clips[1]["start_s"]
            == sync["measured_offset_s"]
            < clips[0]["end_s"]
            < clips[1]["end_s"],
            "续片与主片缺少重叠证据",
        )
    return meta


def verify_adb_media(folder, expected):
    from PIL import Image

    from .share_video import timeline

    row, chain, frames = _derive(folder, expected)
    _check(_json(_read(_artifact(folder, "result.json"))) == _json(row), "ADB 结果与事件复算不符")
    _check((folder / "video.json").exists(), "ADB 录像仍在转码")
    meta = _manifest(folder, row)
    clips = meta["clips"]
    for clip in clips:
        video = _artifact(folder, clip["filename"], ".mp4")
        _check(sha(video) == clip["sha256"], "转码录像摘要不符")
        cutoff = clip["cutoff_s"]
        if meta.get("privacy_abort"):
            times = timeline(video, cutoff, full_black=True)
        else:
            times = timeline(video, cutoff)
        gap = max((b - a for a, b in zip(times, times[1:], strict=False)), default=0)
        _check(
            len(times) == clip["frames"]
            and abs(times[0] - clip["first_pts_s"]) <= 1e-4
            and abs(times[-1] - clip["last_pts_s"]) <= 1e-4
            and abs(gap - clip["max_pts_gap_s"]) <= 1e-4
            and abs(clip["end_s"] - clip["start_s"] - times[-1] + times[0]) <= 1e-4,
            "录像帧数或时间戳不符",
        )
        if cutoff is not None:
            masked = sum(t >= cutoff for t in times)
            _check(
                masked == clip["masked_frames"]
                and len(times) - masked == clip["first_mask_frame"]
                and abs(times[-masked] - clip["first_mask_pts_s"]) <= 1e-4,
                "结算遮罩帧范围不符",
            )
    present = [entry for entry in frames if not entry.get("_privacy_omitted")]
    for entry in present:
        with Image.open(folder / entry["image"], formats=("PNG",)) as image:
            image.verify()
    return dict(
        slot=expected["slot"],
        backend="adb",
        video_sha256=clips[0]["sha256"],
        source_sha256=row["source_sha256"],
        resolution=[1280, 720],
        clips=clips,
        frames=sum(c["frames"] for c in clips),
        last_pts_ms=round(clips[-1]["end_s"] * 1000),
        max_video_gap_ms=round(max(c["max_pts_gap_s"] for c in clips) * 1000),
        logged_frames=len(frames),
        observed_frames=len(present),
        privacy_omitted=[
            dict(image=f["image"], sha256=f["sha256"]) for f in frames if f.get("_privacy_omitted")
        ],
        distinct_images=len({f["sha256"] for f in present}),
        settlement=row["settlement"],
        confirmed_trace=chain,
        new_image_replanned=any(
            a["calls"]
            and b["calls"]
            and b["model_frame"] > a["after_frame"]
            and a["input_sha256"] != b["input_sha256"]
            for a, b in zip(chain, chain[1:], strict=False)
        ),
    )


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    commands = {"finalize": finalize, "eligible": eligible, "privacy-manifest": privacy_manifest}
    parser.add_argument("command", choices=commands)
    parser.add_argument("root", type=Path)
    parser.add_argument("slot")
    parser.add_argument(
        "--out",
        type=Path,
        help="仅适用于 privacy-manifest，须指向导出局目录下的 privacy-omissions.json",
    )
    args = parser.parse_args()
    if args.out and (
        args.command != "privacy-manifest"
        or args.out.name != _OMISSIONS
        or args.out.resolve().is_relative_to(args.root.resolve())
    ):
        parser.error("--out 仅允许向原实验目录之外输出 privacy-omissions.json")
    result = commands[args.command](args.root, args.slot)
    if args.out:
        _write(args.out, result)
    print(_json(result))


if __name__ == "__main__":
    main()
