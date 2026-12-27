import unittest

from ark.repeat_pairs import contrast, reversed_plan, totals


class RepeatTest(unittest.TestCase):
    def test_crossover_only_reorders_conditions(self):
        item = {"order": ["D", "C"], "observation": {"sha": "unchanged"}}
        plan = {"cases": [item], "model": "robot"}
        second = reversed_plan(plan)
        self.assertEqual(item["order"], ["D", "C"])
        self.assertEqual(second["cases"], [{**item, "order": ["C", "D"]}])
        self.assertEqual(second["model"], plan["model"])

    def test_repeatability(self):
        same = contrast("a", "a", "a", "a")
        stable = contrast("x", "w", "x", "w")
        noisy = contrast("x", "y", "x", "x")
        both_switch = contrast("x", "y", "y", "x")
        missing = contrast("x", "y", None, "x")
        self.assertEqual(
            totals([same, stable, noisy, both_switch, missing]),
            dict(
                n=5,
                valid=4,
                first_change=3,
                repeat_change=2,
                c_noise=1,
                d_noise=2,
                stable_change=1,
                stable_same=1,
            ),
        )
        self.assertFalse(missing["valid"])
        self.assertEqual(totals([])["n"], 0)
