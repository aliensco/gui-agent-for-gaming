"""B → A / C 的接口及同帧限制。"""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from agents.coordinator import Coordinator
from agents.roles import Simulated
from contracts import check
from vision.evidence import fixture_feedback, review
from vision.feedback import compare_deploy
from vision.fixtures import generate
from vision.images import crop, read_image, save_image
from vision.perception import BattleVision


class HandoffTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name) / "B"
        generate(cls.root)

    def setUp(self):
        self.v = BattleVision(self.root / "profile.json")

    def test_coordinator(self):
        meta = dict(run_id="integration", t_ms=0)
        frame = check(
            dict(
                **meta,
                event="frame",
                frame_id=5,
                size=[960, 540],
                image="holdout/02.png",
                view="battle",
            )
        )
        fields, detail, board = self.v.observe(self.root, frame)
        self.assertEqual(detail["run_id"], frame["run_id"])
        state = check(dict(**meta, event="state", frame_id=5, **fields))
        policy = check(
            dict(**meta, event="policy", group="G1", generation=0, p_id=None, e_id=None, paths=[])
        )
        planner = Coordinator(self.root, Simulated(), board)
        selected = planner.decide(frame, state, policy, [])
        self.assertEqual(selected["operator"], "星")
        self.assertIn(selected["tile"], self.v.config["tiles"]["high"])
        self.assertTrue(self.v.grid_center(state["calib_id"], selected["tile"]))
        for stem, view in [("17", "battle"), ("direction", "direction"), ("win", "settlement")]:
            self.assertIsNone(
                self.v.observe(
                    self.root, {**frame, "image": "holdout/" + stem + ".png", "view": view}
                )[2]
            )

    def test_feedback(self):
        out = self.root / "evidence"
        review(self.v, self.root / "labels.json", out)
        feedback = fixture_feedback(self.v, self.root)
        self.assertEqual(feedback["status"], "confirmed")
        self.assertEqual(feedback["cost_delta"], -8)

        def read(name):
            return json.loads((out / name).read_text(encoding="utf8"))

        before, after = read("before/state.json"), read("after/state.json")
        action, detail = read("feedback.json")["action"], read("after/details.json")
        for change in (
            dict(direction="left"),
            dict(frame_id=1),
            dict(run_id="different"),
            dict(t_ms=after["t_ms"] + 1),
        ):
            result = compare_deploy({**action, **change}, before, after, detail)
            self.assertEqual(result["status"], "unknown")
        self.assertEqual(compare_deploy(action, before, before, detail)["status"], "unknown")
        self.assertTrue((out / "ranges.png").is_file())
        self.assertEqual(len(read("errors.json")), 1)

    def test_camera_and_paths(self):
        img = read_image(self.root, "holdout/01.png")
        crop(img, self.v.config["landmarks"]["battle"][0]["rect"])[:] = 255
        save_image(self.root / "drift.png", img)
        frame = dict(image="drift.png", size=[960, 540], view="battle")
        state, detail = self.v.inspect(self.root, frame)
        self.assertEqual(state["phase"], "unknown")
        self.assertIn("camera_moved", detail["reasons"])
        with self.assertRaises(ValueError):
            self.v.analyze(self.root, {**frame, "image": "../outside.png"})
