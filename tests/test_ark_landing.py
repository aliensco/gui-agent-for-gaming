"""1-7 演习离线落点复核，只读取已保存截图。"""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from ark.landing import BASELINE, analyze, bars, locate, measure, run
from vision.images import read_image

SOURCE = Path(__file__).resolve().parents[1] / "runs" / "ark-17-pilot"


class GeometryTests(unittest.TestCase):
    def test_short_streaks_and_hud_do_not_count_as_bars(self):
        image = np.zeros((720, 1280, 3), np.uint8)
        for y, width in [(25, 83), (225, 40), (305, 180), (665, 83)]:
            image[y : y + 4, 100 : 100 + width] = [227, 190, 110]
        self.assertEqual(bars(image), [])
        with self.assertRaisesRegex(ValueError, "1280"):
            bars(image[:, :980])

    def test_between_cells_is_not_forced_to_nearest_tile(self):
        with self.assertRaisesRegex(ValueError, "落点未知"):
            locate(dict(midpoint=[353, 463]), False)


@unittest.skipUnless((SOURCE / "events.jsonl").is_file(), "缺少 1-7 现场采集文件")
class LandingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.decision = read_image(SOURCE, "037-decision.png")
        cls.before = read_image(SOURCE, "038-pre-drop.png")
        cls.after = read_image(SOURCE, "041-feedback.png")
        cls.choice = dict(operator="煌", tile="2,4", x=1220, direction="right")

    def test_four_landings_and_two_followups(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "review"
            report = run(SOURCE, out)
            self.assertEqual(json.loads((out / "report.json").read_text(encoding="utf8")), report)
            self.assertGreater(read_image(out, "overlay.png").size, 0)
        self.assertEqual(report["baseline"]["bars"], [])
        self.assertEqual(
            report["summary"], dict(observed=4, matched=3, shifted=1, direction_verified=0)
        )
        steps = report["steps"]
        self.assertEqual([s["operator"] for s in steps], ["山", "能天使", "煌", "艾雅法拉"])
        self.assertEqual([s["observed_tile"] for s in steps], [[2, 3], [1, 2], [3, 4], [1, 4]])
        self.assertEqual(steps[2]["delta_cells"], [1, 0])
        self.assertEqual([c["persisted"] for c in report["checks"]], [3, 4])
        for index, row in enumerate(steps):
            self.assertIsNone(row["direction_observed"])
            self.assertFalse(row["direction_verified"])
            self.assertEqual((row["bars_before"], row["bars_after"]), (index, index + 1))
            self.assertLess(row["highest_remaining_card_score"], 0.75)
            self.assertLess(row["projection"]["residual_cells"], 0.25)

    def test_target_is_not_used_to_infer_actual_landing(self):
        def measured(after, tile):
            return measure(self.decision, self.before, after, dict(self.choice, tile=tile))

        self.assertEqual(measured(self.after, "1,3")["observed_tile"], [3, 4])
        # 只平移内存副本中的新条，检查定位是否确实由图像决定。
        shifted = self.after.copy()
        shifted[458:463, 254:337] = self.after[458:463, 369:452]
        shifted[458:463, 369:452] = 0
        result = measured(shifted, "2,4")
        self.assertEqual(result["observed_tile"], [2, 4])
        self.assertTrue(result["matched"])

    def test_ambiguous_or_missing_bars_are_not_confirmed(self):
        for outcome in ("none", "two", "lost_old"):
            after = self.after.copy()
            if outcome == "none":
                after[458:463, 369:452] = 0
            elif outcome == "two":
                after[458:463, 254:337] = self.after[458:463, 369:452]
            else:
                after[254:259, 176:259] = 0
            with self.subTest(case=outcome), self.assertRaisesRegex(ValueError, "生命条"):
                measure(self.decision, self.before, after, self.choice)

    def test_card_still_present_at_a_different_position(self):
        after = self.after.copy()
        after[638:708, 10:74] = self.before[638:708, 1188:1252]
        with self.assertRaisesRegex(ValueError, "原卡"):
            measure(self.decision, self.before, after, self.choice)

    def test_invalid_frame_digest_is_rejected(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp)
            (source / "events.jsonl").write_bytes((SOURCE / "events.jsonl").read_bytes())
            (source / BASELINE).write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "摘要"):
                analyze(source)
