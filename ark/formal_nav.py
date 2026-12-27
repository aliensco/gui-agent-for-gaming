"""在已登记的有限局号之间导航。只接受匹配的关卡、灰色演习和原始编队。"""

import argparse
import ctypes
import os
import time
from pathlib import Path

import cv2
import numpy as np

from ark import adb_study, study
from ark.connection import CN, adb_path, command
from ark.formal import PRIVATE, ROOT, run
from ark.formation import compare
from ark.observe import foreground
from ark.pilot import PREFIX, SERIAL, must
from ark.transfer import TEAM, result_score


def load(path):
    return cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), 1)


def check():
    must(not (ROOT / "STOP").exists(), "停止信号")
    if os.name == "nt":
        must(not ctypes.windll.user32.GetAsyncKeyState(0x7B) & 0x8000, "F12")


def score(im, crop):
    return float(cv2.matchTemplate(im, crop, cv2.TM_CCOEFF_NORMED).max())


def node(im, stage):
    ref = load(PRIVATE / ("map2.png" if stage == "2-1" else "map1.png"))
    for region in (np.s_[14:63, 18:370], np.s_[626:704, 949:1214]):
        if score(im[region], ref[region]) < 0.89:
            return None
    if stage in ("1-7", "1-8"):
        x = 330 if stage == "1-7" else 638
        tpl = load(PRIVATE / "map1.png")[199:242, x - 31 : x + 31]
    elif stage == "2-1":
        tpl = load(PRIVATE / "node21.png")
    else:
        raise ValueError("未标定关卡")
    r = cv2.matchTemplate(im[65:578], tpl, cv2.TM_CCOEFF_NORMED)
    _, peak, _, (x, y) = cv2.minMaxLoc(r)
    r[max(0, y - 42) : y + 43, max(0, x - 55) : x + 56] = -1
    if peak > 0.93 and peak - float(r.max()) > 0.035:
        return x + tpl.shape[1] // 2, y + 65 + tpl.shape[0] // 2
    return None


def panel(im, stage):
    ref = load(PRIVATE / ("panel" + stage.replace("-", "") + ".png"))
    for region in (
        np.s_[78:154, 852:991],
        np.s_[572:616, 1045:1245],
        np.s_[581:605, 1053:1078],
        np.s_[628:690, 832:1037],
    ):
        if score(im[region], ref[region]) < 0.93 or cv2.absdiff(im[region], ref[region]).mean() > 8:
            return False
    return True


def failure(im):
    ref = load(Path("runs/ark-p16/020-transition.png"))
    return score(im[302:432, 110:425], ref[314:420, 125:411]) > 0.91


class Navigator:
    def __init__(self):
        self.adb = adb_path()
        self.focus = foreground(self.adb, SERIAL, CN)

    def guard(self):
        check()
        must(foreground(self.adb, SERIAL, CN) == self.focus, "前台变化")

    def shot(self):
        self.guard()
        raw = command(self.adb, *PREFIX, "exec-out", "screencap", timeout=6)
        must(
            len(raw) == 1280 * 720 * 4 + 16
            and tuple(np.frombuffer(raw[:12], "<u4")) == (1280, 720, 1),
            "设备画幅错误",
        )
        self.guard()
        return cv2.cvtColor(
            np.frombuffer(raw[16:], np.uint8).reshape(720, 1280, 4), cv2.COLOR_RGBA2BGR
        )

    def tap(self, pos, delay):
        self.guard()
        command(self.adb, *PREFIX, "shell", "input", "tap", *map(str, pos))
        time.sleep(delay)

    def prepare(self, stage):
        check()
        settled = failed = selected = entered = False
        start = time.monotonic()
        while time.monotonic() - start < 95:
            im = self.shot()
            if entered:
                if compare(load(TEAM), im)["matches_reference"]:
                    return
            elif panel(im, stage):
                must(panel(self.shot(), stage), "演习入口变化")
                print("practice", stage, flush=True)
                self.tap((982, 657), 1.5)
                entered = True
            elif not selected:
                if not settled and result_score(im) > 0.83:
                    time.sleep(3)
                    must(result_score(self.shot()) > 0.83, "结算变化")
                    print("leave settlement", flush=True)
                    self.tap((335, 420), 5)
                    settled = True
                elif not failed and not settled and failure(im):
                    must(failure(self.shot()), "失败页变化")
                    self.tap((638, 653), 3)
                    failed = True
                elif pos := node(im, stage):
                    must(node(self.shot(), stage) == pos, "地图变化")
                    print("stage", stage, pos, flush=True)
                    self.tap(pos, 1.35)
                    selected = True
            time.sleep(0.45)
        raise RuntimeError("页面未确认，未开战")


def batch(slots, key):
    must(0 < len(slots) <= 28 and len(set(slots)) == len(slots), "无效局号列表")
    for slot in slots:
        check()
        spec = study.ticket(ROOT, slot)
        must(not (ROOT / "runs" / slot).exists() and not (PRIVATE / slot).exists(), "已有尝试")
        print("prepare", slot, spec["stage"], flush=True)
        Navigator().prepare(spec["stage"])
        run(slot, key)
        row = adb_study.finalize(ROOT, slot)
        print("finished", slot, row["outcome"], row["stars"], row["confirmed"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirmed-practice-slots", nargs="+", required=True)
    parser.add_argument("--key-file", type=Path, required=True)
    args = parser.parse_args()
    batch(args.confirmed_practice_slots, args.key_file)
