"""一次已登记的正式演习。仅适用于已核对的关卡、练习入口与同一队伍。"""

import argparse
import hashlib
import json
import shutil
import time
from pathlib import Path

import cv2
import numpy as np

from ark import adb_study, study
from ark.brain import Brain
from ark.pilot import REF, digest, must
from ark.transfer import REF_DIR, SITES, Transfer, scene
from ark.transfer_map import EXTRA_SITES
from ark.transfer_vision import practice

SITES.update(EXTRA_SITES)
ROOT = Path("runs/formal28")
PRIVATE = Path("data/formal28")


def write(p, obj):
    with p.open("x", encoding="utf-8") as stream:
        json.dump(obj, stream, ensure_ascii=False, indent=2)


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def speed_of(im):
    def roi(im):
        return (im[25:82, 1063:1135].min(axis=2) > 207).astype(np.uint8)

    measured = roi(im)

    def score(name):
        ref = roi(cv2.imdecode(np.frombuffer((REF_DIR / name).read_bytes(), np.uint8), 1))
        return cv2.countNonZero(ref & measured) / max(1, cv2.countNonZero(ref | measured))

    scores = [score(n) for n in ("027-decision.png", "049-after-speed.png")]
    if max(scores) > 0.77 and abs(scores[0] - scores[1]) > 0.14:
        return int(np.argmax(scores)) + 1
    return None


def config(stage):
    profile = dict(stage=stage, projection=SITES[stage], size=[1280, 720], mode="practice")
    return dict(
        model="deepseek-flash",
        max_calls=20,
        max_seconds=172,
        max_age_ms=12000,
        model_timeout=15,
        max_recovery=0,
        drag_px=165,
        calibration="formal-720p-v1-" + stage,
        reference_sha256=REF,
        profile_sha256=digest(json.dumps(profile, ensure_ascii=False).encode()),
        profile=profile,
        speed=2,
        max_placements=4,
        minimum_drag_ms=1250,
        face_tolerance_px=32,
        allow_natural_recovery=True,
        recheck="card+available+cost_non_decrease+slots+life+tile",
        skill_execution="deployment only",
        camera="normal/side",
        transport="Android input",
    )


class Trial(Transfer):
    placement_limit = 4

    def __init__(self, slot, key, root=ROOT, private=PRIVATE):
        self.study = Path(root)
        self.slot = slot
        self.spec = study.ticket(root, slot)
        self.bin = Path(private) / slot
        self.check_global()
        super().__init__(self.spec["stage"], self.study / "runs" / slot, key)
        self.bin.mkdir(exist_ok=False, parents=True)
        selected = adb_study.register(root, slot, config(self.stage))
        must(selected == self.spec, "版本不匹配")
        self.model = Brain(
            selected["group"],
            selected["p_text"],
            selected["e_text"],
            max_calls=20,
            timeout=15,
            client=self.model.client,
        )
        self.model.preflight()
        self.toggled = False

    def check_global(self):
        must(not (self.study / "STOP").exists(), "全局停止")

    def check(self):
        self.check_global()
        super().check()

    def log(self, event, **data):
        if event == "setup":
            data.update(
                mode="ark-adb",
                stage_source="reviewed_map_selection",
                group_trial=True,
                slot=self.slot,
                group=self.spec["group"],
                note="登记演习。静态格位候选，ADB 图像及触控。",
            )
        super().log(event, **data)

    def advance(self, im):
        if not self.speed:
            measured = speed_of(im)
            self.log("speed_check", image=self.latest.name, measured=measured)
            if measured == 1 and not self.toggled and practice(im):
                self.toggled = True
                self._send("tap", (1115, 49), "speed")
                time.sleep(0.28)
                return
            if measured != 2:
                return
            self.speed = True
        if len(self.actions) >= self.placement_limit or self.model.calls >= 20:
            self.autoplay = False
            return
        snap = scene(self.stage, im, self.actions, digest(self.latest.read_bytes()))
        if not snap:
            return
        hud, state, board = snap
        if not any(c["available"] for c in state["cards"]):
            return
        # A 只做一次开局规划。其余组的候选以此刻可支付性为准。
        if self.spec["group"] == "A":
            board["description"] = board["description"].split(" 优先封路")[0] + (
                " 开局一次规划最多四人和四个不同格，后续可等费用，按给定朝向，禁止再次规划。"
                if self.placement_limit == 4
                else " 开局一次规划八人八个不同格，后续可等费用，名称、位置、朝向必须严格按legal和directions。"
            )
        fid, tick = self.number, self.fresh
        self.log(
            "observation", frame_id=fid, image=self.latest.name, hud=hud, state=state, board=board
        )
        action, trace = self.model.decide(self.latest, fid, state, board)
        self.log("decision", trace=trace, action=action, image=self.latest.name)
        print("choice", self.slot, action, flush=True)
        if action["type"] == "deploy" and not self.deploy(action, im, snap, tick):
            self.model.discard(action)
            self.log("stale", action=action)
        if (
            trace.get("reason") == "plan_end"
            or len(self.actions) >= self.placement_limit
            or self.model.calls >= 20
        ):
            self.autoplay = False

    def finish(self):
        self.close()
        if self.proc:
            self.proc.wait(190)
            dest = self.bin / "raw.mp4"
            must(self.video.is_file() and self.video.stat().st_size > 4096, "主片不存在")
            shutil.copyfile(self.video, dest)
            write(self.root / "recording.json", dict(source_sha256=sha(dest)))


def run(slot, key):
    trial = Trial(slot, key)
    try:
        trial.run()
    except Exception as exc:
        trial.log("abort", error=type(exc).__name__, reason=str(exc)[:100])
        raise
    finally:
        trial.finish()
    print("recorded", slot, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--one-confirmed-practice", action="store_true", required=True)
    p.add_argument("--slot", required=True)
    p.add_argument("--key-file", required=True, type=Path)
    a = p.parse_args()
    run(a.slot, a.key_file)
