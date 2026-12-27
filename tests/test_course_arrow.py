import unittest

from ark.arrow_audit import summarize, verdict, windows


def mark(i, t, direction="up"):
    return {"index": i, "pts": t, "direction": direction}


class ArrowAuditTest(unittest.TestCase):
    def test_no_interpolation_across_missing_frames(self):
        self.assertEqual(verdict([]), ("unreadable", None))
        self.assertIsNone(verdict([mark(1, 400), mark(3, 481)])[1])
        self.assertIsNone(verdict([mark(1, 400), mark(2, 580)])[1])
        self.assertIsNone(verdict([mark(1, 400), mark(2, 400)])[1])
        self.assertEqual(verdict([mark(1, 400), mark(2, 441)])[0], "up")
        seq = [mark(1, 400), mark(2, 441), mark(6, 550, "left")]
        self.assertEqual(verdict(seq), ("conflict", None))

    def test_no_direction_is_counted_as_missing(self):
        log = [
            {"event": "recording", "t_ms": 2},
            {"event": "authorized", "action": {"operator": "a", "tile": [2, 2], "direction": "up"}},
        ]
        (step,) = windows(log)
        self.assertIsNone(step["at"])
        self.assertEqual(step["attempts"], 0)

    def test_second_swipe_and_no_confirmation_are_not_first_success(self):
        hit = dict(match=True, confirmed=True, attempts=1, at=400)
        table = summarize([hit, {**hit, "attempts": 2}, {**hit, "confirmed": False}])
        self.assertEqual(table["match"], 3)
        self.assertEqual(table["joint_first"], 1)
