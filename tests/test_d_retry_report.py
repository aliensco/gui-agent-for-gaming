"""核查公开样本，避免把成功提示、禁半组和无法判读的局次混在一起。"""

import csv
import unittest
from pathlib import Path
from unittest.mock import patch

from evolution.d_retry_report import check, motion

ROOT = Path(__file__).resolve().parents[1] / "docs/d-retries"


class Trials(unittest.TestCase):
    def test_evidence(self):
        n, groups = check(ROOT)
        self.assertEqual(n, 13)
        self.assertEqual(groups[("full", "H7-4", "win+align")], [2, 2, 2])
        self.assertEqual(motion(ROOT)["door"], [11, 5])

    def test_another_team_must_not_count_as_same_team(self):
        with (ROOT / "trials.csv").open(encoding="utf8", newline="") as f:
            trials = list(csv.DictReader(f))
        row = next(t for t in trials if t["variant"] == "transfer")
        row["variant"] = "win"
        with patch("evolution.d_retry_report.csv.DictReader", return_value=trials):
            with self.assertRaisesRegex(ValueError, "来源不符"):
                check(ROOT)
