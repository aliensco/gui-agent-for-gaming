"""临时夹具覆盖第二轮复核，不访问实测目录，不调用模型。"""

import copy
import unittest
from unittest.mock import patch

from ark import adb_study, round2_select, study
from tests import test_ark_adb_study as fixtures


class SelectionTest(unittest.TestCase):
    def setUp(self):
        self.trial = fixtures.AdbStudyTest()
        self.addCleanup(self.trial.doCleanups)
        self.trial.setUp()
        self.root = self.trial.root

    def _first(self, group):
        for name in self.trial.slots:
            if not name.startswith(group + "1-"):
                continue
            if name in {"E1-P0", "F1-00"}:
                folder, events = self.trial.fixture(name, terminal="failed")
                board = next(e["board"] for e in events if e["event"] == "observation")
                board["legal"]["甲"].append([3, 3])
                board["directions"].append(dict(tile=[3, 3], direction="right"))
                self.trial.finish(name, events, folder)
            elif name == "E1-E1":
                folder, events = self.trial.fixture(name)
                next(e["after"] for e in events if e["event"] == "receipt")["life"] = 9
                self.trial.finish(name, events, folder)
            elif name == "E1-E0":
                self.trial.record(name, terminal="timeout")
            else:
                self.trial.record(name)

    def test_scan_separates_loss_leak_and_interruption(self):
        self._first("E")
        report = round2_select.scan(self.root, "E")
        self.assertEqual(report["eligible_count"], len(adb_study.eligible(self.root, "E")))
        by_name = {x["slot"]: x for x in report["rows"]}
        self.assertIn("中断", by_name["E1-E0"]["blocked"])
        self.assertIn("漏敌", by_name["E1-P1"]["blocked"])
        self.assertEqual(by_name["E1-E1"]["hud"]["decreases"][0]["after"]["life"], 9)
        self.assertEqual(by_name["E1-E1"]["decisions"][0]["axis"], "E")
        self.assertEqual(report["inspect_first"]["slot"], "E1-P0")
        self.assertNotEqual(
            report["inspect_first"]["parent"], report["inspect_first"]["observed_skill"]
        )
        self.assertFalse((self.root / "E-next.json").exists())

    def test_joint_proposal_review_promotion_and_freeze(self):
        self._first("F")
        report = round2_select.scan(self.root, "F")
        self.assertEqual(report["eligible_count"], 2)
        first = report["inspect_first"]
        self.assertEqual(first["axis"], "P")
        proposal = study.propose(
            self.root, "P", first["slot"], first["frame"], "单元测试", self.root / "mock.json"
        )
        with self.assertRaisesRegex(ValueError, "回执"):
            round2_select.review(self.root, "F", proposal)
        # 仅供单元测试的内存夹具。正式提案不能以此代替付费回执。
        proposal.update(
            answer=dict(choice="reach", reason="测试用", prediction="测试用"),
            usage=dict(
                model="deepseek-flash",
                prompt_tokens=20,
                completion_tokens=5,
                cost_micro_cny=80,
                elapsed_ms=7,
            ),
        )
        info = round2_select.review(self.root, "F", proposal)
        self.assertEqual((info["child"], info["advance_flag"]), ("P3-F", "--spatial"))
        self.assertNotEqual(info["before"], info["after"])
        bad = copy.deepcopy(proposal)
        bad["context"]["slot"] = "test-F1"
        with patch("ark.study._child", side_effect=AssertionError("不能打开留出局")):
            with self.assertRaisesRegex(ValueError, "留出"):
                round2_select.review(self.root, "F", bad)
        study.advance(self.root, "F", reviewer="fixture", spatial=proposal)
        report = round2_select.audit(self.root, "F")
        self.assertIsNone(report["frozen_winners"])
        self.assertEqual(set(report["changes"][0]["scheduled"]), {"F2-10", "F2-11"})
        for name, pair in report["scheduled"].items():
            self.trial.record(name, terminal="settlement" if pair[0] == "P3-F" else "failed")
        frozen = study.freeze(self.root, "F")
        after = round2_select.audit(self.root, "F")
        self.assertEqual(after["frozen_winners"], frozen["winners"])
        self.assertTrue(after["changes"][0]["won"])

    def test_no_evidence_does_not_manufacture_a_child(self):
        for slot in self.trial.slots:
            if slot.startswith("E1-"):
                self.trial.record(slot)
        report = round2_select.scan(self.root, "E")
        self.assertEqual(report["eligible_count"], 0)
        self.assertIsNone(report["inspect_first"])
        study.advance(self.root, "E", reviewer="fixture")
        self.assertEqual(round2_select.audit(self.root, "E")["changes"], [])
