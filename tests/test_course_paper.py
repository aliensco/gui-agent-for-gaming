import unittest

from ark.paper_check import aggregate, exact_two_sided


class PaperTest(unittest.TestCase):
    def test_ties_and_boundaries(self):
        for counts in [(2, 1, 0, 3), (0, 3, 2, 1), (1, 2, 3, 0)]:
            self.assertAlmostEqual(exact_two_sided(*counts), 0.4)
        self.assertEqual(exact_two_sided(3, 0, 3, 0), 1)
        self.assertEqual(exact_two_sided(3, 0, 0, 3), 0.1)
        with self.assertRaises(ValueError):
            exact_two_sided(0, 0, 2, 1)
        with self.assertRaises(ValueError):
            exact_two_sided(2, 1, -1, 4)

    def test_interrupted_episodes_are_in_denominator(self):
        row = dict(outcome="win", stars=3, actions=8, confirmed=7, calls=16, cost_micro_cny=23)
        result = aggregate([row, {**row, "outcome": "interrupted", "stars": None}])
        self.assertEqual((result["n"], result["win"], result["interrupted"]), (2, 1, 1))
        self.assertEqual((result["actions"], result["confirmed"]), (16, 14))
        self.assertEqual(result["three"], 1)
