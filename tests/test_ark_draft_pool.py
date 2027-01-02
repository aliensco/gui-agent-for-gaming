import unittest

from ark.draft_pool import check_draft, split


class PoolTests(unittest.TestCase):
    def test_whole_account_first(self):
        names = [f"干员{i}" for i in range(346)]
        got = split(names, 201344990425897)
        self.assertEqual(got, split(reversed(names), 201344990425897))
        self.assertEqual((346, 173, 173), (got["count"], len(got["allowed"]), len(got["banned"])))
        self.assertFalse(set(got["allowed"]) & set(got["banned"]))
        self.assertNotEqual(got, split(names, 42))
        self.assertEqual(346, len(split(names, 42, full=True)["allowed"]))
        choices = got["allowed"][:93]
        self.assertTrue(check_draft(got, choices, choices[:12]))
        for c, t in [
            (choices + got["banned"][:1], choices[:12]),
            (choices, choices[:11]),
            (choices, choices[:11] + choices[:1]),
            (choices, got["allowed"][90:102]),
        ]:
            with self.assertRaises(ValueError):
                check_draft(got, c, t)

    def test_invalid_input(self):
        names = list("abcdefghijkl")
        for rows in (names, names * 2, names + [""]):
            with self.assertRaises(ValueError):
                split(rows, 1)
