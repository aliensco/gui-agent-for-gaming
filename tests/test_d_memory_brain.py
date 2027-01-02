import unittest
from dataclasses import replace

from evolution.d_memory_brain import MemoryBrain
from evolution.d_rehearsal import Conditions, Opening, Victory
from tests import test_ark_brain as fixtures


class Callback(unittest.TestCase):
    def setUp(self):
        f = self.f = fixtures.ArkBrainTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.grid["directions"] = [
            dict(tile=m["tile"], direction=m["direction"])
            for m in (fixtures.FIRST, fixtures.SECOND)
        ]
        self.key = Conditions.for_team("test", "own", "draft", "cal", {"芬": 1, "克洛丝": 1})
        self.prior = Victory(
            self.key,
            "2026-12-20",
            "source",
            (dict(fixtures.SECOND, slots=8, life=3, kills=0, cost=15),),
        )

    def act(self, b):
        return b.decide(self.f.png, 1, self.f.state, self.f.grid, condition=self.key, slots=8)

    def test_question_charged_and_final_choice_free(self):
        client = fixtures.Stub()
        b = MemoryBrain(self.key, [self.prior], client=client)
        a, t = self.act(b)
        self.assertEqual(a["operator"], "芬")
        self.assertEqual(client.log[0][2:], client.log[1][2:])
        self.assertEqual((b.calls, t["calls"], t["cost_micro_cny"]), (2, 2, 1280))
        b.confirm(a)
        self.assertEqual(len(b._history), 1)

    def test_limit_and_shape_change(self):
        for prior in ([self.prior], []):
            b = MemoryBrain(self.key, prior, client=fixtures.Stub(), max_calls=1)
            self.assertEqual(self.act(b)[1]["calls"], 1)
            with self.assertRaises(ValueError):
                b.decide(
                    self.f.png,
                    2,
                    self.f.state,
                    self.f.grid,
                    condition=replace(self.key, stage="other"),
                    slots=7,
                )

    def test_aligned_first_answer(self):
        current = replace(self.prior, steps=(dict(self.prior.steps[0], **fixtures.FIRST),))
        b = MemoryBrain(self.key, [current], client=fixtures.Stub())
        self.assertEqual(self.act(b)[1]["calls"], 1)

    def test_opening_cannot_override_victory_or_cross_teams(self):
        note = {"首次掉耐久": [2, 1], "首次空位回升": None, "开局实落": []}
        prior = Opening(self.key, "earlier", note, {"door": [1, 4], "lane": [[1, 3]]})
        _, trace = self.act(MemoryBrain(self.key, [], opening=prior, client=fixtures.Stub()))
        self.assertEqual(trace["early_source"], "earlier")
        self.assertEqual(trace["entry_motion"]["door"], [1, 4])
        for old, wins in [
            (prior, [self.prior]),
            (replace(prior, key=replace(self.key, stage="other")), []),
        ]:
            b = MemoryBrain(self.key, wins, opening=old, client=fixtures.Stub())
            self.assertNotIn("early_source", self.act(b)[1])
