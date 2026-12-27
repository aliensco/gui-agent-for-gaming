"""统计边界及临时 ADB 夹具。禁止读取正式实验目录和调用设备、模型。"""

import csv
import hashlib
import json
import unittest
from pathlib import Path

from ark import formal_stats as stats
from tests import test_ark_adb_study as fixture


def primary_rows():
    """口径测试只构造内存字典，不登记任何虚拟胜负。"""
    rows = []
    for group in ("E", "F"):
        for number in range(8):
            rows.append(dict(group=group, phase="train", generation=1 + number // 4, started=True))
        for number in range(3):
            rows.append(
                dict(
                    group=group,
                    phase="test",
                    generation=2,
                    stage="留出",
                    slot=f"{group}{number}",
                    started=True,
                    manual=False,
                    outcome="win" if group == "F" else "loss",
                    p_id="P1",
                    e_id="E1",
                    p_hash="a" * 64,
                    e_hash="b" * 64,
                    duration_ms=100,
                    calls=2,
                    cost_micro_cny=20,
                    invalid=0,
                    first_deploy_ok=True,
                    life=None,
                    kills=None,
                )
            )
    return rows


class StatisticsTests(unittest.TestCase):
    def test_exact_two_sided_and_wilson(self):
        self.assertEqual(stats.fisher(0, 3, 3, 3), 0.1)
        self.assertEqual(stats.fisher(3, 3, 0, 3), 0.1)
        self.assertEqual(stats.fisher(3, 3, 3, 3), 1)
        self.assertEqual(stats.fisher(1, 3, 2, 3), 1)
        self.assertIsNone(stats.fisher(0, 0, 2, 3))
        self.assertIsNone(stats.wilson(0, 0))
        self.assertEqual(stats.wilson(0, 3)[0], 0)
        self.assertAlmostEqual(stats.wilson(3, 3)[0], 0.438503, places=5)
        self.assertEqual(stats.wilson(3, 3)[1], 1)
        with self.assertRaises(ValueError):
            stats.wilson(4, 3)

    def test_only_frozen_slots_and_identical_hash_warning(self):
        rows = primary_rows()
        result = stats._primary(rows)
        self.assertTrue(result["ready"])
        self.assertEqual(result["delta_pp"], 100)
        self.assertEqual(result["fisher_two_sided_p"], 0.1)
        self.assertTrue(result["same_policy_hashes"])
        self.assertIn("不可归因", result["reason"])
        rows[-1]["manual"] = True
        rows[-2]["outcome"] = "interrupted"
        self.assertAlmostEqual(stats._primary(rows)["delta_pp"], 100 / 3)
        rows[-1]["e_hash"] = "c" * 64
        self.assertFalse(stats._primary(rows)["ready"])
        for row in rows:
            if row["phase"] == "test" and row["group"] == "F":
                row["e_hash"] = "c" * 64
        self.assertFalse(stats._primary(rows)["same_policy_hashes"])
        self.assertFalse(stats._primary(rows[1:])["ready"])
        self.assertIsNone(stats._primary(rows[:-1])["delta_pp"])

    def test_batch_is_not_sum_of_concurrent_requests(self):
        events = [
            dict(event="decision", trace=dict(calls=0, roles={})),
            dict(
                event="decision",
                trace=dict(
                    calls=2,
                    elapsed_ms=105,
                    roles=dict(
                        spatial=dict(usage=dict(elapsed_ms=80)),
                        resource=dict(usage=dict(elapsed_ms=100)),
                    ),
                ),
            ),
            dict(event="input_stop", trace=dict(calls=2, elapsed_ms=500, roles={})),
        ]
        result = stats._timings(events)
        self.assertEqual(
            (result["decisions"], result["decision_events"], result["model_batches"]), (1, 2, 2)
        )
        self.assertEqual(result["_batch"], [105, 500])
        self.assertEqual(result["_request"], [80, 100])
        self.assertEqual(stats._latency("request", result["_request"])["request_p95_ms"], 99)
        self.assertIsNone(stats._latency("batch", [])["batch_mean_ms"])


class ReadOnlyTests(unittest.TestCase):
    def setUp(self):
        self.lab = fixture.AdbStudyTest()
        self.lab.setUp()
        self.addCleanup(self.lab.doCleanups)
        self.root = Path(self.lab.root)
        self.out = self.root.parent / "stats"

    def snapshot(self):
        return {
            p.relative_to(self.root): (
                p.stat().st_mtime_ns,
                hashlib.sha256(p.read_bytes()).hexdigest(),
            )
            for p in self.root.rglob("*")
            if p.is_file()
        }

    def test_temporary_study_outputs_without_modifying_sources(self):
        self.lab.record("base-A", repeat=True)
        self.lab.record("base-C", manual=True)
        (self.root / "runs" / "debug").mkdir()
        before = self.snapshot()
        report = stats.run(self.root, self.out)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual((report["totals"]["started"], report["totals"]["wins"]), (2, 1))
        self.assertEqual(report["totals"]["manual"], 1)
        self.assertEqual(report["totals"]["stars_known"], 1)
        self.assertEqual(report["totals"]["three_star_wins"], 1)
        self.assertEqual(report["totals"]["mean_decisions"], 1)
        self.assertEqual(report["totals"]["mean_decision_events"], 1.5)
        self.assertEqual(report["totals"]["mean_confirmed"], 1.5)
        self.assertEqual(report["totals"]["calls"], 3)
        self.assertEqual(report["totals"]["cost_micro_cny"], 588)
        self.assertEqual(report["totals"]["request_mean_ms"], 20)
        self.assertIsNone(report["totals"]["batch_mean_ms"])
        self.assertEqual(report["ignored"], ["debug"])
        self.assertEqual(len(report["missing"]), 26)
        self.assertEqual(len(report["pending_video"]), 2)
        self.assertFalse(report["primary"]["ready"])
        self.assertEqual(json.loads((self.out / "report.json").read_text(encoding="utf8")), report)
        self.assertIn("主比较暂不计算", (self.out / "report.md").read_text(encoding="utf8"))
        with (self.out / "episodes.csv").open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 28)
        self.assertEqual(rows[0]["decisions"], "1")
        self.assertEqual(rows[0]["decision_events"], "2")
        self.assertEqual(rows[1]["decisions"], "")
        self.assertTrue((self.out / "groups.csv").exists())
        with self.assertRaises(FileExistsError):
            stats.run(self.root, self.out)
        with self.assertRaises(ValueError):
            stats.run(self.root, self.root / "unsafe")

    def test_modified_result_and_duplicate_sources_are_excluded(self):
        self.lab.record("base-B", source="duplicate")
        self.lab.record("base-C", source="duplicate")
        self.lab.record("base-D")
        path = self.root / "runs" / "base-D" / "result.json"
        row = json.loads(path.read_text(encoding="utf8"))
        row["calls"] += 1
        path.write_text(json.dumps(row), encoding="utf8")
        result = stats.analyze(self.root)
        self.assertEqual(result["invalid_evidence"], ["base-B", "base-C", "base-D"])
        self.assertEqual(result["totals"]["started"], 0)
        self.assertIsNone(result["totals"]["win_rate"])
        self.assertIsNone(result["primary"]["delta_pp"])
