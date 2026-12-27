import unittest
from unittest.mock import patch

import numpy as np

from ark import field_guide as guide
from ark import pressure, repair_trial, transfer
from ark import round2_maps as maps


class PressureTests(unittest.TestCase):
    def setUp(self):
        self.im = np.zeros((720, 1280, 3), np.uint8)
        self.tile = (2, 3)
        self.x, self.y = maps.center("2-4", 2, 3, high=True)
        self.cx = self.x - 40
        self.cy = self.y + 34
        self.who = dict(
            operator="克洛丝", tile=[2, 3], direction="left", frame_id=13, type="deploy"
        )

    def test_short_bar_uses_stable_left_edge(self):
        self.im[self.cy : self.cy + 5, self.cx : self.cx + 8] = (229, 187, 108)
        self.assertFalse(maps.locate("2-4", self.im, self.tile, True))
        self.assertEqual(pressure.strip(self.im, "2-4", self.tile, True)["w"], 8)
        self.assertIsNone(pressure.strip(np.roll(self.im, 19, axis=1), "2-4", self.tile, True))
        self.im[self.cy + 9 : self.cy + 14, self.cx : self.cx + 8] = (229, 187, 108)
        self.assertIsNone(pressure.strip(self.im, "2-4", self.tile, True))

    def test_no_credit_when_ambiguous_or_no_new_cooldown(self):
        self.im[self.cy : self.cy + 5, self.cx : self.cx + 8] = (229, 187, 108)
        after = np.zeros_like(self.im)
        self.assertFalse(pressure.exchange("2-4", [self.who], self.im, after))
        after[647:702, 150:226, 2] = 185
        result = pressure.exchange("2-4", [self.who], self.im, after)
        self.assertEqual(result["exchange"]["departed"], self.who)
        self.assertFalse(pressure.exchange("2-4", [self.who] * 2, self.im, after))
        after[self.cy : self.cy + 5, self.cx : self.cx + 8] = (229, 187, 108)
        self.assertFalse(pressure.exchange("2-4", [self.who], self.im, after))

    def test_visual_warning_rejects_blank_and_wrong_color(self):
        rng = np.random.default_rng(42)
        tpl = rng.integers(10, 170, size=(86, 62, 3), dtype=np.uint8)
        tpl[:, :, 2] = 5
        with patch.object(pressure, "templates", return_value=[tpl]):
            self.assertFalse(pressure.threats(self.im, "2-4"))
            self.im[91:177, 407:469] = tpl
            self.assertFalse(pressure.threats(self.im, "2-4"))
            tpl[25:68, 10:25] = (3, 10, 205)
            self.im[91:177, 407:469] = tpl
            self.assertEqual(pressure.threats(self.im, "2-4")[0]["tile"], [2, 1])

    def test_no_unsafe_high_tile_when_detected(self):
        snapshot = (
            {"life": 5},
            {"cards": [{"name": "克洛丝"}]},
            {"legal": {"克洛丝": [[2, 3], [2, 4], [2, 5]]}, "description": "已部署先锋"},
        )
        incoming = [dict(tile=[2, 1], similarity=0.92)]
        with repair_trial.profile(), patch.object(pressure, "threats", return_value=incoming):
            _, _, board = pressure.protect(
                snapshot, "2-4", self.im, [dict(operator="讯使", tile=[1, 5])]
            )
            self.assertEqual(board["legal"]["克洛丝"], [[2, 4], [2, 5]])
            self.assertIn("克洛丝", board["description"])

    def test_followup_has_its_own_registration_and_patch_lifetime(self):
        original = maps.EXTRA_SITES["2-4"]
        reader = transfer.scene
        self.assertEqual(len(guide.SLOTS), 9)
        with repair_trial.protocol(), guide.profile():
            self.assertEqual(len(guide.SLOTS), 3)
            self.assertIs(transfer.scene, pressure.scene)
            self.assertEqual(guide.config("2-4")["max_placements"], 10)
            self.assertEqual(guide.plan()["protocol"], "post-hoc-pressure-2-4-v1")
            self.assertNotEqual(maps.EXTRA_SITES["2-4"], original)
        self.assertEqual(len(guide.SLOTS), 9)
        self.assertIs(transfer.scene, reader)
        self.assertEqual(maps.EXTRA_SITES["2-4"], original)
