"""只用临时 PNG 与感知替身，实际执行帧顺序、回执、方向与结算复核。"""

import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np

from ark.connection import CN
from ark.replay import replay


class Eye:
    size = (128, 64)
    geo = None
    positive = [([1, 2], "left", None)]
    config = {"operators": {"甲": {"range": [[1, 0]]}}}
    tiles = [[1, 2]]
    reference_hashes = set()
    reference_pixels = set()
    phase = "win"

    def __init__(self):
        self.geo = self

    def calibration_id(self, view):
        return view

    def grid_center(self, _cid, _tile):
        return [64, 32]

    def measure(self, _view, _tile, pt):
        return dict(passed=pt == [64, 32])

    def inspect(self, folder, frame):
        i = frame["frame_id"]
        view = ("battle", "drag", "direction", "battle", "settlement", "settlement")[i - 1]
        st = dict(
            phase=self.phase if i > 4 else "battle",
            calib_id="battle",
            cost=14 if i == 1 else 5,
            life=3,
            kills=0,
            occupied=[] if i == 1 else [[1, 2]],
            cards=[dict(name="甲", available=True, cost=9, center=[14, 32])] if i == 1 else [],
        )
        detail = dict(
            run_id=frame["run_id"],
            frame_id=i,
            view=view,
            legal={"甲": [[1, 2]] if i == 1 else []},
            tiles=[dict(tile=[1, 2], direction="left", status="occupied")],
            scores=dict(avatars={"甲": 0.2}),
            avatar_threshold=0.8,
        )
        return st, detail


class ReplayTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "report"
        self.frames = []
        self.eye = Eye()
        self.cfg = SimpleNamespace(size=[128, 64], stage="1-7", drag_px=30)
        for i, role in enumerate(
            ("recheck", "holding-drag", "direction", "feedback", "observe", "settlement"), 1
        ):
            a = np.full((64, 128, 3), i * 20, np.uint8)
            a[:20] = 255
            png = cv2.imencode(".png", a)[1].tobytes()
            name = f"capture-{i:05}.png"
            (self.root / name).write_bytes(png)
            self.frames.append(
                dict(
                    event="frame",
                    frame_id=i,
                    t_ms=i * 100,
                    image=name,
                    size=[128, 64],
                    run_id="r",
                    package=CN,
                    role=role,
                    source="adb-readonly",
                    sha256=hashlib.sha256(png).hexdigest(),
                )
            )
        self.action = dict(operator="甲", tile=[1, 2], direction="left")
        self.labels = dict(
            stage="1-7",
            hud=[dict(frame_id=1, cost=14, life=3, kills=0)],
            settlement="win",
            deployments=[
                dict(before=1, drag=2, facing=3, after=4, drag_pixel=[64, 32], **self.action)
            ],
        )

    def review(self, machine=False):
        index = self.root / ("events.jsonl" if machine else "records.jsonl")
        index.write_text("".join(json.dumps(x) + "\n" for x in self.frames), encoding="utf8")
        path = self.root / "manual.json"
        path.write_text(json.dumps(self.labels), encoding="utf8")
        with patch("ark.replay.load_config", return_value=(self.cfg, self.eye, None)):
            return replay(self.root, self.root / "session.json", self.out, path)

    def test_manual_feedback_never_counts_as_auto(self):
        r = self.review()
        self.assertEqual(r["consistent_deployments"], 1)
        self.assertEqual(r["hud"]["correct"], dict(cost=1, life=1, kills=1))
        self.assertTrue(r["settlement"]["matches"])
        self.assertFalse(r["counts_toward_study"])
        self.assertIsNone(r["autonomous_win"])
        self.assertFalse((self.out / "result.json").exists())
        self.assertEqual(
            len((self.out / "frames.jsonl").read_text(encoding="utf8").splitlines()), 6
        )
        with self.assertRaisesRegex(ValueError, "已存在"):
            self.review()

    def test_single_terminal_is_not_settlement(self):
        self.frames.pop()
        self.assertIsNone(self.review()["settlement"]["observed"])

    def test_wrong_facing_and_hud(self):
        self.labels["deployments"][0]["direction"] = "up"
        self.labels["hud"][0]["cost"] = 17
        report = self.review()
        self.assertEqual(report["consistent_deployments"], 0)
        self.assertFalse(report["deployments"][0]["checks"]["legal_direction"])
        self.assertEqual(report["hud"]["correct"]["cost"], 0)

    def test_reject_tampered_png(self):
        self.frames[0]["sha256"] = "changed"
        with self.assertRaisesRegex(ValueError, "摘要"):
            self.review()
        self.assertFalse(self.out.exists())

    def test_leakage_rejected(self):
        self.eye.reference_hashes = {self.frames[0]["sha256"]}
        with self.assertRaisesRegex(ValueError, "标定集"):
            self.review()

    def test_reject_reordered_frames(self):
        self.frames[0]["frame_id"] = 5
        with self.assertRaisesRegex(ValueError, "帧号"):
            self.review()

    def test_recorded_action_requires_correct_endpoints(self):
        self.labels.pop("deployments")
        act = dict(
            event="action",
            run_id="r",
            t_ms=150,
            action_id="a",
            type="deploy",
            frame_id=1,
            **self.action,
        )
        self.frames.extend(
            [
                dict(
                    event="action",
                    payload=act,
                    run_id="r",
                    card=[13, 32],
                    drag=[64, 32],
                    face=[64, 32],
                    end=[34, 32],
                ),
                dict(
                    event="receipt",
                    action_id="a",
                    after_frame=4,
                    result=dict(status="confirmed"),
                    run_id="r",
                ),
            ]
        )
        result = self.review(True)
        self.assertEqual(result["source"], "recorded_action_log")
        self.assertFalse(result["deployments"][0]["checks"]["matches_logged_parameters"])
        self.assertEqual(result["consistent_deployments"], 0)
        self.assertFalse(result["counts_toward_study"])


if __name__ == "__main__":
    unittest.main()
