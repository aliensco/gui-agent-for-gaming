import unittest
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from ark.trial import badges, check_trial, ending

ROOT = Path("runs/ark-17-pilot")


class TrialAuditTests(unittest.TestCase):
    def test_solid_or_blank_is_not_three_badges(self):
        for color in ((0, 0, 0), (254, 210, 32)):
            with self.assertRaises(ValueError):
                badges(np.full((346, 400, 3), color, np.uint8))

    @unittest.skipUnless((ROOT / "trial.mp4").exists(), "需要配套的实机验证材料")
    def test_one_pilot(self):
        result = check_trial()
        self.assertEqual(
            (result["deployed"], result["tile_matches"], result["arrow_matches"]), (4, 3, 4)
        )
        self.assertEqual(result["planner_micro_cny"], 8450)
        self.assertFalse(result["counts_toward_study"])
        self.assertFalse(result["settlement"]["full_video"])
        self.assertEqual(len(result["settlement"]["badge_pixels"]), 2)

    @unittest.skipUnless((ROOT / "trial.mp4").exists(), "需要配套的实机验证材料")
    def test_reject_older_settlement(self):
        with self.assertRaisesRegex(ValueError, "时序"):
            ending(ROOT, datetime(2027, 1, 1, tzinfo=UTC))
