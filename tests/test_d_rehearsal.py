import unittest
from dataclasses import replace
from pathlib import Path

from evolution.d_rehearsal import Conditions, Victory, latest


class RehearsalTests(unittest.TestCase):
    def test_never_mix_teams(self):
        k = Conditions.for_team("map", "account", "seed1", "cal", {"甲": 1})
        a = Victory(k, "2026-02-12", "a", ())
        older = replace(a, time="2026-02-11", log="older")
        for key in (
            replace(k, stage="other"),
            replace(k, account="other"),
            replace(k, draft="seed2"),
            replace(k, calibration="new"),
            replace(k, gear=(("甲", 2),)),
        ):
            different = replace(a, key=key, time="2026-02-13")
            self.assertIs(latest([None, older, a, different], k), a)
            self.assertIsNone(a.advise(key, [], {}, 1))
        self.assertIsNone(latest([None], k))

    def test_exclude_incomplete_sources(self):
        k = Conditions.for_team("map", "account", "seed", "cal", {"甲": 1})
        rec = dict(
            condition=k,
            autonomous=True,
            decisions=1,
            external_reference=False,
            stars=3,
            status="有效",
        )
        for change in (
            dict(autonomous=False),
            dict(external_reference=True),
            dict(decisions=0),
            dict(stars=2),
            dict(status="中断"),
        ):
            self.assertIsNone(Victory.read(Path("."), k, {**rec, **change}))
