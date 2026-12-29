"""单局转场试验。只接受已选演习的固定队伍。录屏和未裁切帧保存在本地私有目录。"""

import argparse
import math
import shutil
import time
from pathlib import Path

import cv2
import numpy as np

from ark.brain import Brain, BrainError
from ark.formation import compare
from ark.pilot import FACING, HIGH, PREFIX, Pilot, command, digest, face_geometry, must
from ark.study import SKILLS
from ark.transfer_map import anchors, center, locate
from ark.transfer_vision import cards, practice, read_hud

REF_DIR = Path("runs/ark-17-pilot")
TEAM = Path("data/ready-1848/capture-00001.png")
# 人工按静态地形筛选的路口与朝向，无波次、时刻和预排部署名单。
SITES = {
    "1-6": (
        [(3, 3, "left"), (5, 3, "right")],
        [(4, 2, "left"), (5, 4, "right")],
        "唯一蓝门(4,3)，左侧有上下两个红门，先防左邻(3,3)，兼顾右邻(5,3)。",
    ),
    "1-8": (
        [(2, 1, "right"), (2, 5, "right")],
        [(2, 2, "right"), (2, 4, "right")],
        "蓝门(0,1)和(0,5)，上下两条独立通道。注意还没有近战防守的蓝门。",
    ),
}
ELIGIBLE = {"山", "风笛", "棘刺", "煌", "能天使", "艾雅法拉"}


def result_score(image):
    # 仅比对「行动结束」字样，不推断星数。
    ref = cv2.imdecode(
        np.frombuffer((REF_DIR / "result/capture-00001.png").read_bytes(), np.uint8), 1
    )
    return float(
        cv2.matchTemplate(image[153:282, 20:390], ref[130:209, 55:355], cv2.TM_CCOEFF_NORMED).max()
    )


def scene(stage, im, deployed, image_sha):
    hud = read_hud(im)
    if not (
        practice(im)
        and anchors(stage, im)["map_ok"]
        and hud["cost"] is not None
        and hud["slots"]
        and hud["life"]
    ):
        return None
    used = {a["operator"] for a in deployed}
    occupied = [a["tile"] for a in deployed]
    legal = {}
    ground, high, description = SITES[stage]
    found = []
    for card in cards(im, hud["cost"]):
        name = card["name"]
        if name not in ELIGIBLE or name in used:
            continue
        free = [
            [x, y]
            for x, y, _ in (high if name in HIGH else ground)
            if [x, y] not in occupied and not locate(stage, im, [x, y], name in HIGH)
        ]
        if free:
            legal[name] = free
            found.append(card)
    state = dict(
        phase="battle",
        life=hud["life"],
        kills=hud["kills"],
        cost=hud["cost"],
        occupied=occupied,
        cards=found,
        calib_id="transfer-" + stage,
    )
    board = dict(
        legal=legal,
        directions=[dict(tile=[x, y], direction=d) for x, y, d in ground + high],
        description=stage
        + "，"
        + description
        + " 优先封路，其次用远程补输出。只给可用者提案，每个可用者尽量至少一条，方向按给定组合。",
        frame_sha256=image_sha,
    )
    return hud, state, board


class Transfer(Pilot):
    sample_interval = 0.36
    minimum_drag_ms = 1250
    max_seconds = 172
    drag_ms_per_pixel = 2.15
    face_swipe_ms = 410
    direction_retries = 0

    def __init__(self, stage, root, key):
        must(stage in SITES, "未登记关卡")
        self.stage = stage
        super().__init__(root, TEAM, key)
        self.model = Brain(
            "D",
            *((SKILLS / n / "SKILL.md").read_text(encoding="utf8") for n in ["P1", "E1"]),
            max_calls=20,
            client=self.model.client,
        )
        self.model.preflight()
        self.autoplay = True
        self.speed = False
        self.finish_frames = 0
        self.first_result = None
        self.battle_seen = False
        self.missed = 0

    def observe(self, name, keep=True):
        self.check()
        begin = time.monotonic()
        raw = command(self.adb, *PREFIX, "exec-out", "screencap", timeout=6)
        must(
            len(raw) == 1280 * 720 * 4 + 16
            and tuple(np.frombuffer(raw[:12], "<u4")) == (1280, 720, 1),
            "画面变化",
        )
        im = cv2.cvtColor(
            np.frombuffer(raw[16:], np.uint8).reshape(720, 1280, 4), cv2.COLOR_RGBA2BGR
        )
        self.check()
        self.fresh = begin
        if keep:
            self.save_frame(im, name)
        return im

    def save_frame(self, im, name):
        self.number += 1
        path = self.root / f"{self.number:03d}-{name}.png"
        data = cv2.imencode(".png", im, [cv2.IMWRITE_PNG_COMPRESSION, 2])[1].tobytes()
        path.write_bytes(data)
        self.latest = path
        self.log(
            "frame",
            image=path.name,
            sha256=digest(data),
            capture_ms=round((time.monotonic() - self.fresh) * 1000),
        )
        print(path.name, flush=True)

    def start_once(self):
        ref = cv2.imdecode(np.frombuffer(self.ref.read_bytes(), np.uint8), 1)
        must(compare(ref, self.observe("before"))["matches_reference"], "编队不符")
        self.record()
        im = self.observe("formation")
        must(compare(ref, im)["matches_reference"], "编队变化")
        self.started = time.monotonic()
        self._send("tap", (1102, 513), "one_practice")

    def deploy(self, action, origin, old, observed_at):
        name, tile = action["operator"], action["tile"]
        high = name in HIGH
        im = self.observe("pre-drop")
        state = scene(self.stage, im, self.actions, digest(self.latest.read_bytes()))
        if state is None:
            return False
        hud, obs, board = state
        fresh = next((c for c in obs["cards"] if c["name"] == name and c["available"]), None)
        stale = next(c for c in old[1]["cards"] if c["name"] == name)
        if not (
            fresh
            and fresh["center"] == stale["center"]
            and tile in board["legal"].get(name, [])
            and time.monotonic() - observed_at < 12
            and hud["slots"] == old[0]["slots"]
            and hud["life"] == old[0]["life"]
            and hud["cost"] >= old[0]["cost"]
        ):
            return False
        x, y = fresh["center"]
        if cv2.absdiff(origin[638:708, x - 30 : x + 30], im[638:708, x - 30 : x + 30]).mean() > 30:
            return False
        dest = center(self.stage, *tile, side=True, high=high)
        self.log("authorized", action=action, image=self.latest.name, hud=hud)
        duration = max(
            self.minimum_drag_ms, round(math.dist((x, y), dest) * self.drag_ms_per_pixel)
        )
        self._send("swipe", (x, y, *dest, duration), "place-" + name)
        time.sleep(0.28)
        select = self.observe("selector")
        # Only allow a fresh model decision after two independent negative receipts.
        if practice(select) and self.missed == 0:

            def unchanged(frame):
                obs = scene(self.stage, frame, self.actions, digest(self.latest.read_bytes()))
                return (
                    obs is not None
                    and obs[0]["slots"] == hud["slots"]
                    and fresh in obs[1]["cards"]
                    and tile in obs[2]["legal"].get(name, [])
                )

            if unchanged(select):
                time.sleep(0.45)
                if unchanged(self.observe("no-placement")):
                    self.missed += 1
                    self.log("no_placement", action=action)
                    return False
        complete_selector = True
        try:
            geometry = face_geometry(select, dest)
        except ValueError:
            from ark.edge_face import edge_face

            complete_selector = False
            geometry = edge_face(select, dest)
        self.log("geometry", **geometry)
        must(geometry["aligned"], "选向框偏格，停止操作")
        x, y = dest
        dx, dy = FACING[action["direction"]]
        swipe = (x, y, x + dx, y + dy)
        retry_enabled = (
            type(self.direction_retries) is int
            and self.direction_retries == 1
            and complete_selector
        )
        durations = (self.face_swipe_ms, 950) if retry_enabled else (self.face_swipe_ms,)
        after = None
        for attempt, milliseconds in enumerate(durations):
            if attempt:
                # 三次回执均未确认。末次反馈与独立新图都必须仍显示同一完整选向框。
                def same_selector(image):
                    current = face_geometry(image, dest)
                    must(
                        current["aligned"]
                        and current["requested"] == geometry["requested"] == list(dest)
                        and max(current["offset_px"], geometry["offset_px"]) <= 32
                        and math.dist(current["midpoint"], geometry["midpoint"]) <= 12
                        and all(
                            min(math.dist(p, q) for q in geometry["corners"]) <= 18
                            for p in current["corners"]
                        ),
                        "选向框变化，禁止补发",
                    )
                    return current

                must(after is not None, "没有失败回执，禁止补发")
                same_selector(after)
                checked = same_selector(self.observe("retry"))
                self.check()
                must(time.monotonic() - self.fresh < 3, "选向复查帧过期")
                self.log("direction_retry", image=self.latest.name, action=action, geometry=checked)
            self._send("swipe", (*swipe, milliseconds), "direction-" + action["direction"])
            time.sleep(0.53)
            prior_exchange = None
            for _ in range(3):
                after = self.observe("feedback")
                post = read_hud(after)
                absent = all(c["name"] != name for c in cards(after, post["cost"]))
                located = locate(self.stage, after, tile, high)
                ok = practice(after) and absent and located and post["slots"] == hud["slots"] - 1
                evidence = {}
                if (
                    hasattr(self, "exchange")
                    and practice(after)
                    and absent
                    and located
                    and post["slots"] == hud["slots"]
                    and self.actions
                ):
                    evidence = self.exchange(im, after)
                    ok = bool(evidence and evidence == prior_exchange)
                prior_exchange = evidence
                self.log(
                    "receipt",
                    image=self.latest.name,
                    action=action,
                    absent=absent,
                    located=located,
                    before=hud,
                    after=post,
                    ok=ok,
                    **evidence,
                )
                print("receipt", name, tile, ok, absent, located, post, flush=True)
                if ok:
                    self.actions.append(action)
                    self.model.confirm(action)
                    return True
                time.sleep(0.24)
        raise ValueError("无法核实落点，停止操作")

    def advance(self, im):
        snap = scene(self.stage, im, self.actions, digest(self.latest.read_bytes()))
        if not snap:
            return
        hud, state, board = snap
        if len(self.actions) >= 4 or self.model.calls >= 20:
            if not self.speed and self.actions and time.monotonic() - self.fresh < 2:
                self.speed = True
                self._send("tap", (1115, 49), "speed")
            self.autoplay = False
            return
        if not any(c["available"] for c in state["cards"]):
            return
        fid = self.number
        tick = self.fresh
        self.log(
            "observation", frame_id=fid, image=self.latest.name, hud=hud, state=state, board=board
        )
        action, trace = self.model.decide(self.latest, fid, state, board)
        self.log("decision", trace=trace, action=action, image=self.latest.name)
        print("decision", action, flush=True)
        if action["type"] == "deploy" and not self.deploy(action, im, snap, tick):
            self.model.discard(action)
            self.log("stale", action=action)

    def process_view(self, im):
        self.save_frame(im, "view")
        self.log("view", hud=read_hud(im))
        if self.autoplay:
            self.advance(im)

    def run(self):
        self.start_once()
        last = 0
        while time.monotonic() - self.started < self.max_seconds:
            time.sleep(self.sample_interval if self.autoplay else 0.72)
            im = self.observe("probe", False)
            t = time.monotonic() - self.started
            failure = Path("runs/ark-p16/020-transition.png")
            if not practice(im) and failure.exists():
                template = cv2.imdecode(np.frombuffer(failure.read_bytes(), np.uint8), 1)[
                    314:420, 125:411
                ]
                if (
                    cv2.matchTemplate(im[302:432, 110:425], template, cv2.TM_CCOEFF_NORMED).max()
                    > 0.91
                ):
                    self.save_frame(im, "failure")
                    self.log("failed")
                    return
            if result_score(im) > 0.77:
                if self.first_result is None:
                    self.first_result = time.monotonic()
                    self.autoplay = False
                    self.log("result_title")
                    continue
                if time.monotonic() - self.first_result < 2.3:
                    continue
                self.save_frame(im[46:392, :400], "settlement")
                self.autoplay = False
                self.finish_frames += 1
                if self.finish_frames >= 2:
                    self.log("settlement", count=2)
                    return
                continue
            self.finish_frames = 0
            valid = practice(im) and anchors(self.stage, im)["map_ok"]
            if not valid:
                if t - last > 4:
                    self.save_frame(im, "transition")
                    last = t
                    self.log("transition", practice=practice(im), anchors=anchors(self.stage, im))
                continue
            if not self.battle_seen:
                self.battle_seen = True
                self.save_frame(im, "battle")
                self.log("battle", hud=read_hud(im), anchors=anchors(self.stage, im))
                continue
            if self.autoplay or t - last >= 6:
                last = t
                try:
                    self.process_view(im)
                except (BrainError, ValueError) as exc:
                    self.autoplay = False
                    self.log(
                        "input_stop", reason=str(exc)[:110], trace=getattr(exc, "trace", {})
                    )
                    print("input_stop", str(exc)[:110], flush=True)
        self.log("timeout")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--stage", required=True, choices=SITES)
    p.add_argument("--one-confirmed-practice", required=True, action="store_true")
    p.add_argument("--key-file", type=Path, required=True)
    p.add_argument("--private-out", type=Path, required=True)
    args = p.parse_args()
    client = Transfer(args.stage, args.private_out, args.key_file)
    try:
        client.run()
    finally:
        client.close()
        if hasattr(client, "video") and client.video.is_file() and client.proc.poll() is not None:
            shutil.copyfile(client.video, client.root / "raw.mp4")


if __name__ == "__main__":
    main()
