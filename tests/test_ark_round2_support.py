"""覆盖关系只用小型事件和临时登记目录验证。"""

import csv
import hashlib
import json
import unittest

from ark import round2_support as support
from tests import test_ark_adb_study as fixture


class Events:
    def __init__(self):
        self.events = []
        self.ok = []
        self.log("battle")

    def log(self, event, **data):
        self.events.append(dict(event=event, t_ms=1000 + 100 * len(self.events), **data))

    def deploy(self, name, x, y, direction="right", mode="ok"):
        a = dict(type="deploy", operator=name, tile=[x, y], direction=direction)
        if mode == "stale":
            self.log("stale", action=a)
            return
        self.log("authorized", action=a)
        self.log("dispatch", reason="place-" + name)
        if mode == "no":
            self.log("no_placement", action=a)
            self.log("stale", action=a)
            return
        if mode == "offset":
            self.log("geometry", aligned=False)
            self.log("input_stop")
            return
        self.log("dispatch", reason="direction-" + direction)

        def receipt(ok):
            self.log(
                "receipt",
                action=a,
                ok=ok,
                located=ok,
                absent=ok,
                before={"slots": 5},
                after={"slots": 5 - int(ok)},
            )

        if mode in ("retry", "failed"):
            receipt(False)
            receipt(False)
            if mode == "failed":
                self.log("input_stop")
                return
            self.log("direction_retry", action=a)
            self.log("dispatch", reason="direction-" + direction)
        receipt(True)
        self.ok.append(a)

    def finish(self):
        self.log("end", dispatched=self.ok)
        return self.events


class GeometryTests(unittest.TestCase):
    def test_all_four_orientations(self):
        for direction, (x0, x1, y0, y1) in {
            "right": (-1, 2, -1, 1),
            "left": (-2, 1, -1, 1),
            "up": (-1, 1, -2, 1),
            "down": (-1, 1, -1, 2),
        }.items():
            for x in range(-3, 4):
                for y in range(-3, 4):
                    result = support.geometry((5, 4), direction, (5 + x, 4 + y))
                    self.assertEqual(result["covered"], x0 <= x <= x1 and y0 <= y <= y1)

    def test_independent_order_pairing_and_retries(self):
        trial = Events()
        trial.deploy("夜莺", 4, 3, mode="stale")
        trial.deploy("夜莺", 4, 3, mode="no")
        trial.deploy("讯使", 3, 2)
        trial.deploy("夜莺", 4, 3, mode="retry")
        trial.deploy("红豆", 6, 4)
        trial.deploy("克洛丝", 7, 4)
        detail, attempts, pairs = support.review_events(trial.finish())
        self.assertEqual(
            (detail["attempts"], detail["confirmed"], detail["unconfirmed"]), (5, 4, 1)
        )
        self.assertEqual((detail["stale"], detail["no_place"], detail["retries"]), (1, 1, 1))
        self.assertEqual((detail["negative"], detail["recovered"]), (2, 1))
        self.assertEqual(detail["order"], "讯使 → 夜莺 → 红豆 → 克洛丝")
        self.assertEqual([a["seq"] for a in attempts], [None, 1, 2, 3, 4])
        self.assertEqual((detail["first_medic"], detail["first_melee"]), (2, 1))
        self.assertEqual((detail["melee_pairs"], detail["melee_hits"]), (2, 2))
        self.assertEqual((detail["prior_hits"], detail["later_hits"]), (1, 1))
        self.assertEqual([p["covered"] for p in pairs], [True, True, False])
        self.assertLess(pairs[0]["lag_ms"], 0)
        self.assertGreater(pairs[1]["lag_ms"], 0)
        self.assertEqual(detail["missed"], "克洛丝")

    def test_dual_coverage_keeps_later_placements_separate(self):
        for names in [("讯使", "克洛丝", "夜莺"), ("讯使", "夜莺", "克洛丝")]:
            trial = Events()
            for name in names:
                x, y = {"讯使": (6, 4), "克洛丝": (3, 2), "夜莺": (4, 3)}[name]
                trial.deploy(name, x, y)
            detail, _, _ = support.review_events(trial.finish())
            self.assertEqual((detail["trios"], detail["dual"]), (1, 1))
            self.assertEqual(detail["prior_dual"], int(names[-1] == "夜莺"))
            self.assertEqual(detail["role_order"], int(names[-1] == "夜莺"))

    def test_unconfirmed_medic_cannot_cover(self):
        for mode in ("offset", "no", "failed"):
            trial = Events()
            trial.deploy("蛇屠箱", 3, 3)
            trial.deploy("夜莺", 2, 3, mode=mode)
            detail, attempts, pairs = support.review_events(trial.finish())
            self.assertEqual(detail["confirmed"], 1)
            self.assertEqual(detail["unconfirmed"], 1)
            self.assertEqual(detail["medic"], 0)
            self.assertEqual(pairs, [])
            self.assertIsNone(attempts[1]["seq"])

    def test_malformed_receipt_and_end_are_rejected(self):
        trial = Events()
        trial.deploy("夜莺", 2, 3)
        events = trial.finish()
        events[-2]["before"]["slots"] = 4
        with self.assertRaises(ValueError):
            support.review_events(events)
        events[-2]["before"]["slots"] = 5
        events[-1]["dispatched"] = []
        with self.assertRaises(ValueError):
            support.review_events(events)


class RegistrationTests(unittest.TestCase):
    def new_lab(self, src):
        lab = fixture.AdbStudyTest()
        lab.setUp()
        self.addCleanup(lab.doCleanups)
        f, events = lab.fixture("base-A", repeat=True, source=src)
        events = json.loads(
            json.dumps(events, ensure_ascii=False).replace("甲", "山").replace("乙", "夜莺")
        )
        lab.finish("base-A", events, f)
        return lab.root

    @staticmethod
    def snapshot(root):
        return {
            p.relative_to(root): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*")
            if p.is_file()
        }

    def test_two_studies_keep_source_and_missing_slots(self):
        first, second = self.new_lab("first"), self.new_lab("second")
        before = [self.snapshot(p) for p in (first, second)]
        out = first.parent / "support"
        data = support.run(first, second, out)
        self.assertEqual(before, [self.snapshot(p) for p in (first, second)])
        self.assertEqual(len(data["groups"]), 24)
        self.assertEqual(len(data["episodes"]), 56)
        self.assertEqual(len(data["pairs"]), 2)
        self.assertEqual(len(data["actions"]), 4)
        self.assertEqual(data["totals"][0]["with_hit"], 1)
        self.assertEqual(data["totals"][1]["started"], 1)
        self.assertEqual(data["totals"][1]["planned"], 28)
        self.assertIn("不能证明同时存活", (out / "support.md").read_text(encoding="utf8"))
        for name in ("groups", "episodes", "actions", "pairs"):
            path = out / (name + ".csv")
            self.assertTrue(path.read_bytes().startswith(b"\xef\xbb\xbf"))
            with path.open(encoding="utf-8-sig", newline="") as stream:
                self.assertEqual(len(list(csv.DictReader(stream))), len(data[name]))
        with self.assertRaises(FileExistsError):
            support.run(first, second, out)
        with self.assertRaises(ValueError):
            support.run(first, second, second / "forbidden")

    def test_shared_source_blocked(self):
        first, second = self.new_lab("same"), self.new_lab("same")
        with self.assertRaisesRegex(ValueError, "共用原始录像"):
            support.analyze(first, second)
        with self.assertRaises(ValueError):
            support.analyze(first, first)

    def test_bad_log_excluded_and_never_invented(self):
        first, second = self.new_lab("first"), self.new_lab("second")
        (first / "runs" / "base-A" / "events.jsonl").write_text("{}", encoding="utf8")
        data = support.analyze(first, second)
        self.assertEqual(data["episodes"][0]["status"], "证据异常")
        self.assertEqual(data["totals"][0]["started"], 0)
        self.assertEqual(data["totals"][0]["confirmed"], 0)
        self.assertEqual(data["totals"][1]["confirmed"], 2)
