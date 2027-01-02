import unittest

from ark.opening_review import evidence, gaps, prompt


def view(kills, life, slots):
    return dict(event="view", hud=dict(total=40, kills=kills, life=life, slots=slots))


class EvidenceTests(unittest.TestCase):
    def test_timing(self):
        move = dict(type="deploy", operator="乙", tile=[2, 1], direction="left")
        action = dict(event="receipt", action=move, ok=True)
        events = [view(0, 3, 9), dict(action, ok=False), action, view(1, 3, 8)]
        self.assertIsNone(evidence(events + [view(25, 2, 8)]))
        note = evidence(events + [view(3, 2, 8), view(5, 2, 9)])
        self.assertEqual(note["首次掉耐久"], [3, 1])
        self.assertEqual(note["首次空位回升"], [5, 1])
        self.assertIn("乙", prompt(note))

    def test_unblocked(self):
        ctx = dict(
            legal={"甲": [[2, 1]]},
            directions=[dict(tile=[2, 1], direction="up")],
            state=dict(occupied=[], cards=[dict(name="甲", cost=12)]),
        )

        def sample(visible):
            return gaps(
                {"首次掉耐久": [3, 2]},
                {(3, 1): [(2, 1), (1, 1)]},
                [dict(operator="甲", tile=[1, 1], visible=visible)],
                {"甲": 1},
                ctx,
                1,
            )

        self.assertIsNone(sample(True))
        self.assertTrue(sample(False))
        ctx["state"]["occupied"] = [[2, 1]]
        self.assertIsNone(sample(False))
