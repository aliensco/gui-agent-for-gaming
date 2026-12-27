"""Second, isolated 28-practice experiment. Reuse the original controller with a reviewed profile."""

import argparse
import contextlib
import json
import os
import shutil
import subprocess
import time
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np

from ark import adb_study, formal, formal_nav, pilot, study, transfer
from ark import round2_maps as maps
from ark.formal import sha, speed_of
from ark.formal_nav import load
from ark.pilot import must
from ark.round2_face import safe_face
from ark.transfer_vision import practice, read_hud

ROOT = Path("runs/round2c")
PRIVATE = Path("data/round2c-private")
CAL = Path("data/round2-safe")
TEAM = CAL / "formation.png"
REF = "1bcc78a0a62be0f017319162907f7f1ed77b7dcb4ed697439b4a78c9b2504d92"
HIGH = {"克洛丝", "炎熔", "能天使", "艾雅法拉", "夜莺"}
ELIGIBLE = {
    "克洛丝",
    "炎熔",
    "红豆",
    "玫兰莎",
    "讯使",
    "蛇屠箱",
    "艾雅法拉",
    "夜莺",
    "能天使",
    "棘刺",
    "塞雷娅",
    "煌",
}
BLOCK = {"讯使", "蛇屠箱", "塞雷娅", "煌", "棘刺"}
RANGED = HIGH - {"夜莺"}
LANES = {
    "2-2": [(7, 2), (7, 3), (7, 4)],
    "3-1": [(7, 3), (7, 4), (8, 2)],
    "2-4": [(1, 3), (1, 5), (2, 2)],
}
STATIC = False
original_config = formal.config
original_scene = transfer.scene
original_practice = practice
original_geometry = transfer.face_geometry


def geometry(im, dest):
    try:
        return original_geometry(im, dest)
    except ValueError:
        return safe_face(im, dest)


@cache
def cues():
    return load(CAL / "cues.png")


def practice(im):
    if original_practice(im):
        return True
    if im.shape != (720, 1280, 3):
        return False
    ref = cues()
    title = np.s_[51:72, 602:677]
    if formal_nav.score(im[title], ref[title]) < 0.82:
        return False
    b, g, r = cv2.split(im[53:70, 455:797].astype(np.int16))
    if ((r > g + 43) & (r > b + 43)).mean() < 0.68:
        return False
    for x, y in ((1185, 1208), (1208, 1234)):
        u = ref[35:73, x:y].min(axis=2) > 219
        v = im[35:73, x:y].min(axis=2) > 219
        if (u & v).sum() < 0.86 * (u | v).sum():
            return False
    return True


def node(im, stage):
    ref = load(CAL / ("map" + stage.replace("-", "") + ".png"))
    for index in (np.s_[14:63, 18:370], np.s_[626:704, 949:1214]):
        if formal_nav.score(im[index], ref[index]) < 0.86:
            return None
    tpl = load(CAL / ("node" + stage.replace("-", "") + ".png"))
    m = cv2.matchTemplate(im[65:600], tpl, cv2.TM_CCOEFF_NORMED)
    _, p, _, (x, y) = cv2.minMaxLoc(m)
    m[max(0, y - 45) : y + 46, max(0, x - 55) : x + 56] = -1
    if p > 0.93 and p - float(m.max()) > 0.035:
        return x + tpl.shape[1] // 2, y + 65 + tpl.shape[0] // 2
    return None


def settings(stage):
    cfg = original_config(stage)
    cfg.update(
        calibration="round2-720p-v1-" + stage,
        eligible=sorted(ELIGIBLE),
        speed_after_battle_ms=37000,
        direction_retries=1,
        face_swipe_ms=780,
        opening="adaptive-vanguard-v2",
        max_placements=8,
        opening_filter=True,
        simultaneous_casualty=True,
        reserve_when_stable=None,
        max_seconds=265,
        overlap_at_s=148,
        minimum_drag_ms=1550,
        drag_ms_per_pixel=2.75,
        cards_sha256=sha(CAL / "bar.png"),
        prices_sha256=sha(CAL / "icons.json"),
    )
    return cfg


def cardbar(im, cost):
    specs = json.loads((CAL / "icons.json").read_text(encoding="utf8"))
    bar = im[623:717]
    ref = load(CAL / "bar.png")
    found = []
    for name, (price, x) in specs.items():
        icon = ref[15:85, x - 32 : x + 32]
        grid = cv2.matchTemplate(bar, icon, cv2.TM_CCOEFF_NORMED)
        _, peak, _, (u, v) = cv2.minMaxLoc(grid)
        if peak < 0.8:
            continue
        grid[:, max(0, u - 45) : u + 46] = -1
        if grid.max() >= 0.78 and peak - grid.max() < 0.09:
            continue
        lit = bar[v : v + 70, u : u + 64].mean() >= 0.70 * icon.mean()
        found.append(
            dict(
                name=name,
                cost=price,
                center=[u + 32, 668],
                available=bool(lit and type(cost) is int and price <= cost <= 99),
            )
        )
    return sorted(
        (
            c
            for c in found
            if all(c is q or abs(c["center"][0] - q["center"][0]) > 60 for q in found)
        ),
        key=lambda c: c["center"][0],
    )


def covers(site, tile):
    x, y, d = site
    a, b = tile[0] - x, tile[1] - y
    u, v = {"right": (a, b), "left": (-a, -b), "down": (b, -a), "up": (-b, a)}[d]
    return -1 <= u <= 2 and abs(v) <= 1


def support(stage, im, deployed, hud, state, board):
    legal = board["legal"]
    high = maps.EXTRA_SITES[stage][1]
    present = [a for a in deployed if maps.locate(stage, im, a["tile"], a["operator"] in HIGH)]
    # A short occlusion alone cannot prove a casualty. Require a free-slot change too.
    lost = hud["slots"] > 8 - len(deployed)
    live = present if lost else deployed
    front = [a["tile"] for a in live if a["operator"] not in HIGH]
    ranged = [a["tile"] for a in live if a["operator"] in RANGED]
    healed = any(a["operator"] == "夜莺" for a in deployed)
    free = [s for s in high if list(s[:2]) in legal.get("夜莺", [])]
    board["description"] += (
        f" 已确认部署{[(a['operator'], a['tile']) for a in deployed]}，本帧蓝条可见{[a['operator'] for a in present]}，余位提示减员{lost}。"
    )
    if STATIC:
        return

    def restrict(names, quality=None):
        pool = {k: v for k, v in legal.items() if k in names}
        if quality and pool:
            best = max(quality(t) for tiles in pool.values() for t in tiles)
            pool = {k: [t for t in tiles if quality(t) == best] for k, tiles in pool.items()}
        board["legal"] = {k: v for k, v in pool.items() if v}
        state["cards"] = [c for c in state["cards"] if c["name"] in board["legal"]]

    def pairs(t):
        return any(covers(s, t) and any(covers(s, h[:2]) and h != s for h in free) for s in free)

    def lane_priority(t):
        return (int(tuple(t) in LANES[stage]), int(pairs(t)) if not healed and not ranged else 0)

    if not front:
        restrict(BLOCK if BLOCK.intersection(legal) else ELIGIBLE - HIGH, lane_priority)
    elif not ranged and not healed:

        def reserve(t):
            return max(
                (
                    2 * int(covers(s, t)) + int(any(covers(s, f) for f in front))
                    for s in free
                    if list(s[:2]) != t
                ),
                default=0,
            )

        restrict(RANGED, reserve)
    elif not healed:

        def coverage(t):
            s = next(q for q in free if list(q[:2]) == t)
            return sum(covers(s, target) for target in front) + 2 * sum(
                covers(s, target) for target in ranged
            )

        restrict({"夜莺"}, coverage)
    elif not ranged:
        restrict(RANGED)
    elif len(front) < 2 and BLOCK.intersection(legal):
        restrict(BLOCK, lane_priority)
    elif len(ranged) < 2 and {"艾雅法拉", "能天使"}.intersection(legal):
        restrict({"艾雅法拉", "能天使"})
    elif len(front) < 3 and BLOCK.intersection(legal):
        restrict(BLOCK, lane_priority)
    elif "克洛丝" in legal:
        nurse = next(a for a in deployed if a["operator"] == "夜莺")
        site = (*nurse["tile"], nurse["direction"])
        legal["克洛丝"] = [t for t in legal["克洛丝"] if covers(site, t)]
        restrict(ELIGIBLE)


def scene(stage, im, deployed, image_sha):
    snap = original_scene(stage, im, deployed, image_sha)
    if not snap:
        return None
    hud, state, board = snap
    board["description"] = (
        board["description"].split(" 优先封路")[0]
        + f" 要道{LANES[stage]}。主动提前布防，按给定格位和朝向。先锋讯使先拦截回费，速射能天使或克洛丝尽早覆盖多路，再用夜莺同时治疗射手和先锋，然后塞雷娅或蛇屠箱封另一条路，补艾雅法拉群攻和煌或棘刺守路。夜莺向右覆盖相对横向-1至2、纵向正负1格，随朝向旋转。根据生命、余位和实际来敌调整，空路或减员时优先堵漏，避免高压出生点。尽早部署，最多八人，候选次序无优先级。"
    )
    support(stage, im, deployed, hud, state, board)
    return hud, state, board


@contextlib.contextmanager
def profile():
    """Scope map, card and roster dependencies to a single serial run. No disk edits."""
    must(sha(TEAM) == REF, "未经确认的队伍模板")
    with contextlib.ExitStack() as stack:
        for mod, fields in (
            (pilot, dict(REF=REF)),
            (
                transfer,
                dict(
                    TEAM=TEAM,
                    SITES=maps.EXTRA_SITES,
                    ELIGIBLE=ELIGIBLE,
                    HIGH=HIGH,
                    practice=practice,
                    face_geometry=geometry,
                    cards=cardbar,
                    center=maps.center,
                    anchors=maps.anchors,
                    locate=maps.locate,
                    scene=scene,
                ),
            ),
            (
                formal,
                dict(
                    REF=REF, SITES=maps.EXTRA_SITES, config=settings, scene=scene, practice=practice
                ),
            ),
            (formal_nav, dict(TEAM=TEAM, ROOT=ROOT, PRIVATE=CAL, node=node)),
        ):
            stack.enter_context(patch.multiple(mod, **fields))
        yield


class Opening:
    """Begin at normal speed. On the first safe probe after 37 seconds switch exactly once."""

    began = None
    acceleration_sent = False
    disabled = False
    minimum_drag_ms = 1550
    drag_ms_per_pixel = 2.75
    face_swipe_ms = 780
    direction_retries = 1

    def log(self, event, **data):
        super().log(event, **data)
        if event == "battle":
            self.began = time.monotonic()
            self.speed = True
        if event in {"input_stop", "guard_stop", "abort"}:
            self.disabled = True

    def observe(self, name, keep=True):
        im = super().observe(name, keep)
        if (
            name == "probe"
            and self.began
            and not self.disabled
            and not self.acceleration_sent
            and time.monotonic() - self.began >= 37
            and practice(im)
            and maps.anchors(self.stage, im)["map_ok"]
            and speed_of(im) == 1
        ):
            self.save_frame(im, "speed")
            self.log("speed_check", image=self.latest.name, measured=1)
            self._send("tap", (1115, 49), "speed")
            self.acceleration_sent = True
            time.sleep(0.28)
            return super().observe(name, keep)
        return im


class Registered(Opening, formal.Trial):
    """Long fights use an overlapping second recording. No input after handover."""

    max_seconds = 265
    placement_limit = 8

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.model.opening_filter = True

    primary = None
    overlap_started = None
    primary_closing = False

    def exchange(self, before, after):
        """Require newly red cooldown area and disappearance of exactly one known HP bar."""

        def red(im):
            b, g, r = cv2.split(im[643:706].astype(np.int16))
            return int(((r > 60) & (r > g * 2 + 18) & (r > b * 1.6 + 12)).sum())

        if red(after) - red(before) < 1800:
            return {}

        def visible(im, a):
            return maps.locate(self.stage, im, a["tile"], a["operator"] in HIGH)

        lost = [a for a in self.actions if visible(before, a) and not visible(after, a)]
        if len(lost) != 1:
            return {}
        return dict(
            exchange=dict(
                departed=lost[0], before_visible=True, after_visible=False, cooldown_added=True
            )
        )

    def log(self, event, **data):
        if event == "end" and self.primary:
            data.update(video=self.primary.video.name, continuation_video=self.video.name)
        super().log(event, **data)

    def rollover(self):
        self.check()
        self.disabled = True
        self.autoplay = False
        first = SimpleNamespace(adb=self.adb, proc=self.proc, video=self.video, pid=self.pid)
        target = self.video.with_name("ark-ext-" + str(time.time_ns()) + ".mp4")
        must(not target.exists(), "续片已存在")
        formal.write(self.bin / "backup.json", dict(utc=pilot.now(), name=target.name))
        proc = subprocess.Popen(
            [
                str(self.adb),
                *pilot.PREFIX,
                "shell",
                "screenrecord",
                "--time-limit",
                "140",
                "--bit-rate",
                "4500000",
                "/mnt/shared/Pictures/" + target.name,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            env={
                k: v
                for k, v in os.environ.items()
                if not k.startswith(("ADB_", "ANDROID_ADB_", "DEEPSEEK_"))
            },
        )
        for _ in range(12):
            time.sleep(0.3)
            self.check()
            must(proc.poll() is None, "续片启动失败")
            if target.exists() and target.stat().st_size > 2000:
                for pid in (
                    pilot.command(self.adb, *pilot.PREFIX, "shell", "pidof", "screenrecord")
                    .decode()
                    .split()
                ):
                    if not pid.isdigit() or pid == self.pid:
                        continue
                    args = pilot.command(
                        self.adb, *pilot.PREFIX, "shell", "ps", "-o", "ARGS", "-p", pid
                    )
                    if target.name.encode() in args:
                        self.primary = first
                        self.video, self.pid, self.proc = target, pid, proc
                        self.overlap_started = time.monotonic()
                        return
        raise ValueError("未确认续片")

    def observe(self, name, keep=True):
        if name == "probe" and not self.primary and time.monotonic() - self.started >= 148:
            self.rollover()
        # A long overlap between two Android encoders previously stalled SystemUI.
        # Stop just our first recorder after 12 s of overlap. Leave the second
        # active, with the original no-input rule and observation deadline.
        if (
            self.primary
            and not self.primary_closing
            and self.overlap_started is not None
            and time.monotonic() - self.overlap_started >= 12
        ):
            self.check()
            must(self.proc.poll() is None and self.video.stat().st_size > 2000, "续片已停止")
            pilot.Pilot.stop_video(self.primary)
            self.primary_closing = True
        return super().observe(name, keep)

    def stop_video(self):
        try:
            super().stop_video()
        finally:
            if self.primary:
                pilot.Pilot.stop_video(self.primary)

    def finish(self):
        if not self.primary:
            return super().finish()
        self.close()
        self.proc.wait(145)
        self.primary.proc.wait(45)
        shutil.copyfile(self.video, self.bin / "backup.mp4")
        dest = self.bin / "raw.mp4"
        shutil.copyfile(self.primary.video, dest)
        formal.write(self.root / "recording.json", dict(source_sha256=sha(dest)))


class TestRun(Opening, transfer.Transfer):
    """One separately identified calibration exercise. Never enters a scored slot."""

    __test__ = False

    def __init__(self, stage, root, key, read_only):
        super().__init__(stage, root, key)
        self.read_only = read_only
        self.toggled = False
        self.speed = False

    def check(self):
        super().check()
        must(not (ROOT / "STOP").exists(), "全局停止")

    def advance(self, im):
        if not self.speed:
            measured = speed_of(im)
            if measured == 1 and not self.toggled and practice(im):
                self.toggled = True
                self._send("tap", (1115, 49), "speed")
                return
            if measured != 2:
                return
            self.speed = True
        if self.read_only:
            hud = read_hud(im)
            print(hud, flush=True)
            if (hud["cost"] or 0) >= 24:
                must(not (CAL / "bar.png").exists(), "已采集卡栏")
                (CAL / "bar.png").write_bytes(cv2.imencode(".png", im[623:717])[1].tobytes())
                self.autoplay = False
            return
        super().advance(im)


def pilot_run(name, key, stage, read_only):
    must(name.isalnum(), "校准局号")
    root = Path("data/round2-pilots") / name
    t = TestRun(stage, root, key, read_only)
    try:
        t.run()
    finally:
        t.close()
        if t.proc:
            t.proc.wait(190)
    print("calibration end", name, flush=True)


def run_slot(slot, key):
    global STATIC
    STATIC = study.ticket(ROOT, slot)["group"] == "A"
    t = Registered(slot, key, ROOT, PRIVATE)
    try:
        t.run()
    except Exception as exc:
        t.log("abort", error=type(exc).__name__, reason=str(exc)[:100])
        raise
    finally:
        t.finish()
    row = adb_study.finalize(ROOT, slot)
    print(
        "finished",
        slot,
        row["outcome"],
        row["stars"],
        row["confirmed"],
        row["life"],
        row["failures"],
        flush=True,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--key-file", type=Path, required=True)
    p.add_argument("--practice", action="store_true", required=True)
    p.add_argument("--stage", choices=maps.EXTRA_SITES, default="3-1")
    p.add_argument("--pilot")
    p.add_argument("--collect", action="store_true")
    p.add_argument("--prepare", action="store_true")
    p.add_argument("--slots", nargs="+")
    a = p.parse_args()
    must(bool(a.pilot) != bool(a.slots), "选择独立调试或已登记实验")
    with profile():
        if a.pilot:
            if a.prepare:
                formal_nav.Navigator().prepare(a.stage)
            pilot_run(a.pilot, a.key_file, a.stage, a.collect)
        else:
            for name in a.slots:
                spec = study.ticket(ROOT, name)
                must(
                    not (ROOT / "runs" / name).exists() and not (PRIVATE / name).exists(),
                    "局号已使用",
                )
                print("prepare", name, spec["stage"], flush=True)
                formal_nav.Navigator().prepare(spec["stage"])
                run_slot(name, a.key_file)
