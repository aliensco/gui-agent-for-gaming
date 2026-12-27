"""不依赖模拟器、CLI 或联网的 B 岗端到端回归。"""

import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from contracts import check
from vision.evaluate import evaluate
from vision.fixtures import generate
from vision.images import crop, read_image, save_image
from vision.perception import BattleVision


class PerceptionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name) / "视觉样本"
        generate(cls.root)

    def setUp(self):
        self.vision = BattleVision(self.root / "profile.json")
        self.index = 0

    def inspect(self, stem, view="unknown", size=None):
        self.index += 1
        meta = dict(run_id="offline", frame_id=self.index, t_ms=self.index * 100)
        frame = check(
            dict(
                **meta,
                event="frame",
                image=f"holdout/{stem}.png",
                size=size or list(self.vision.size),
                view=view,
            )
        )
        state, detail = self.vision.inspect(self.root, frame)
        check(dict(**meta, event="state", **state))
        self.assertEqual(detail["frame_id"], self.index)
        return state, detail

    def test_holdout(self):
        result = evaluate(self.vision, self.root / "labels.json", self.root / "复核")
        self.assertEqual(result["source"], "synthetic")
        self.assertEqual(
            (result["cost_n"], result["cost_correct"], result["cost_unknown"]), (20, 19, 1)
        )
        self.assertEqual(
            (result["center_n"], result["center_correct"], result["center_view_correct"]),
            (10, 10, 10),
        )
        self.assertEqual((result["life_correct"], result["kills_correct"]), (20, 20))
        self.assertTrue(result["reorder_passed"] and result["passed"])

    def test_state_and_reordered_cards(self):
        frame = dict(image="holdout/01.png", size=list(self.vision.size), view="battle")
        initial = self.vision.analyze(self.root, frame)
        state, detail = self.inspect("01", "battle")
        self.assertEqual(initial, state)
        self.assertIn([2, 2], detail["legal"]["岩"])
        self.assertNotIn([2, 2], detail["legal"]["星"])
        self.assertEqual(state["cards"][1]["center"], [245, 472])
        after, detail = self.inspect("02")
        self.assertEqual([c["name"] for c in after["cards"]], ["星", "岚"])
        self.assertEqual(after["cards"][0]["center"], [117, 472])
        self.assertEqual(after["occupied"], [[2, 2]])
        self.assertEqual(
            [t["direction"] for t in detail["tiles"] if t["status"] == "occupied"], ["right"]
        )

    def test_cost_threshold_cooldown_and_missing_value(self):
        for stem, cost, ready in (
            ("03", 0, []),
            ("04", 8, []),
            ("05", 9, ["岩"]),
            ("01", 24, ["岩", "星"]),
            ("17", None, []),
        ):
            with self.subTest(stem=stem):
                state, _ = self.inspect(stem)
                self.assertEqual(state["cost"], cost)
                self.assertEqual([c["cost"] for c in state["cards"]], [9, 12, 15])
                self.assertEqual([c["name"] for c in state["cards"] if c["available"]], ready)

    def test_view_changes_and_settlement_invalidate_previous_id(self):
        old, points = None, set()
        for stem, view in (("01", "battle"), ("drag", "drag"), ("direction", "direction")):
            state, detail = self.inspect(stem)
            self.assertEqual(detail["view"], view)
            with self.assertRaises(ValueError):
                self.vision.grid_center(old, [2, 2])
            old = state["calib_id"]
            points.add(tuple(self.vision.grid_center(old, [2, 2])))
        self.assertEqual(len(points), 3)
        for kind in ("win", "loss"):
            img = read_image(self.root, f"holdout/{kind}.png")
            self.assertNotIn(sha256(img.tobytes()).hexdigest(), self.vision.reference_pixels)
            state, detail = self.inspect(kind, "settlement")
            self.assertEqual((state["phase"], detail["view"]), (kind, "settlement"))
            self.assertIsNone(state["calib_id"])
            with self.assertRaises(ValueError):
                self.vision.grid_center(old, [2, 2])

    def test_invalid_scene_or_size_cancels_mapping(self):
        image = read_image(self.root, "holdout/01.png")
        save_image(self.root / "holdout/short.png", image[:-1])
        image[:] = 0
        save_image(self.root / "holdout/blank.png", image)
        for stem, options in (
            ("short", {}),
            ("blank", {}),
            ("01", {"size": [320, 240]}),
            ("01", {"view": "drag"}),
        ):
            previous, _ = self.inspect("01")
            state, detail = self.inspect(stem, **options)
            self.assertEqual(state["phase"], "unknown")
            self.assertTrue(detail["reasons"])
            self.assertFalse(state["cards"])
            with self.assertRaises(ValueError):
                self.vision.grid_center(previous["calib_id"], [2, 2])

    def test_obscured_tile_disables_deployment(self):
        image = read_image(self.root, "holdout/01.png")
        before, _ = self.inspect("01")
        x, y = self.vision.grid_center(before["calib_id"], [2, 2])
        image[y - 22 : y + 22, x - 22 : x + 22] = 255
        save_image(self.root / "holdout/blocked.png", image)
        state, detail = self.inspect("blocked")
        self.assertEqual((state["phase"], state["calib_id"]), ("unknown", None))
        self.assertFalse(detail["legal"])
        self.assertFalse(any(c["available"] for c in state["cards"]))
        self.assertTrue(any(t["status"] == "unknown" for t in detail["tiles"]))

    def test_duplicate_avatar_is_not_a_valid_target(self):
        image = read_image(self.root, "holdout/01.png")
        icon = self.vision.config["operators"]["岩"]["icon"]["rect"]
        crop(image, [480, 433, *icon[2:]])[:] = crop(image, icon)
        save_image(self.root / "holdout/duplicate.png", image)
        state, detail = self.inspect("duplicate")
        self.assertNotIn("岩", [c["name"] for c in state["cards"]])
        self.assertIn("duplicate_avatar:岩", detail["reasons"])
