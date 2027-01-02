import copy
import unittest

from ark.winning_line import line, prompt, suggest


class WinTests(unittest.TestCase):
    def setUp(self):
        move = dict(type="deploy", operator="甲", tile=[2, 3], direction="up")
        prev = dict(kills=0, cost=15, life=3, slots=8)
        receipt = dict(event="receipt", ok=True, action=move, before=prev)
        self.steps = line([dict(event="decision"), dict(receipt, ok=False), receipt])
        self.card = dict(name="甲", available=True, cost=11)
        self.ctx = dict(
            legal={"甲": [[2, 3]]},
            directions=[dict(tile=[2, 3], direction="up")],
            state=dict(occupied=[], life=3, cost=11, cards=[self.card]),
        )

    def test_one_proven_action_at_a_time(self):
        self.assertEqual(1, len(self.steps))
        self.assertEqual(0, suggest(self.steps, [], self.ctx, 8)["need"])
        self.assertIsNone(suggest(self.steps, self.steps, self.ctx, 7))
        self.ctx["state"]["cost"] = 9
        self.assertIsNone(suggest(self.steps, [], self.ctx, 8))
        self.card["available"] = False
        hint = suggest(self.steps, [], self.ctx, 8)
        self.assertEqual(hint["need"], 2)
        self.assertIn("wait_for", prompt(hint))

    def test_divergence(self):
        self.assertIsNone(suggest(self.steps, [], self.ctx, 7))
        other = dict(self.steps[0], direction="down")
        self.assertIsNone(suggest([*self.steps, *self.steps], [other], self.ctx, 8))
        for attr, value in (("life", 2), ("occupied", [[2, 3]]), ("cards", [])):
            ctx = copy.deepcopy(self.ctx)
            ctx["state"][attr] = value
            self.assertIsNone(suggest(self.steps, [], ctx, 8))
        self.ctx["directions"] = []
        self.assertIsNone(suggest(self.steps, [], self.ctx, 8))
        self.assertEqual("", prompt(None))

    def test_no_banned_names_in_transfer(self):
        from ark.winning_line import outline, transfer_prompt

        ref = [*self.steps, dict(self.steps[0], tile=[3, 3], operator="乙")]
        steps = outline(
            ref,
            {"甲": "群愈师", "乙": "尖兵"},
            {"甲": 1, "乙": 2},
            {"丙": 2},
            {"丙": [[2, 3]], "乙": [[3, 3]]},
        )
        self.assertEqual(steps, [[0, "群愈师", None, [2, 3], "up"]])
        self.assertNotIn("甲", transfer_prompt(steps))

    def test_ambiguous_or_stopped(self):
        from ark.winning_line import has_three_stars

        self.assertFalse(has_three_stars(".", [dict(event="usage")]))
        self.assertFalse(has_three_stars(".", [dict(event="abort"), dict(event="usage")]))
        frames = [dict(event="frame", image="001-settlement.png")] * 2
        self.assertFalse(has_three_stars(".", frames + [dict(event="usage")]))

    def test_review_compares_facing_and_funding(self):
        from ark.winning_line import reconsider

        hint = suggest(self.steps, [], self.ctx, 8)
        self.assertFalse(reconsider(hint, self.steps[0], None))
        self.assertIn("方向up", reconsider(hint, dict(self.steps[0], direction="left"), None))
        self.assertIsNone(reconsider(None, None, None))
        waiting = dict(hint, need=1)
        self.assertFalse(reconsider(waiting, None, "甲"))
        self.assertIn("等费", reconsider(waiting, self.steps[0], None))
