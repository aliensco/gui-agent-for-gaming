"""Offline checks for the secondary holdout timing table."""

import unittest

from ark.formal_actions import sequence, timing


class FormalActionsTest(unittest.TestCase):
    def test_timing_distinguishes_actions_from_confirmations(self):
        events = [
            {"t_ms": 20, "event": "battle", "hud": {"life": 8}},
            {"t_ms": 80, "event": "receipt", "ok": False, "after": {"life": None}},
            {"t_ms": 130, "event": "receipt", "ok": True, "after": {"life": 8}},
            {"t_ms": 200, "event": "view", "hud": {"life": 7}},
        ]
        self.assertEqual(timing(events), [0.11, None, 0.18])
        self.assertEqual(timing([]), [None, None, None])

    def test_sequence_uses_dispatched_moves(self):
        action = {"operator": "山", "tile": [4, 1], "direction": "left"}
        first = {"event": "authorized", "action": action}
        sent = {"event": "dispatch", "reason": "place-山"}
        face = {"event": "dispatch", "reason": "direction-left"}
        self.assertEqual(sequence([first, sent, face, first]), (("山", 4, 1, "left"),))
        self.assertRaises(ValueError, sequence, [sent])
        self.assertRaises(ValueError, sequence, [first, dict(sent, reason="place-煌")])
