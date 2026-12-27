import unittest

import numpy as np

from ark import action_walk, edge_trial, fixed_practice


class LateStudyTest(unittest.TestCase):
    def test_only_the_detector_changes(self):
        old = fixed_practice.schedule()
        ref = fixed_practice.ticket("fixed-24-1")
        with edge_trial.protocol():
            new = fixed_practice.schedule()
            self.assertEqual(list(new["slots"]), list(edge_trial.SLOTS))
            for ticket in new["slots"].values():
                self.assertEqual(ticket["clipped_outline"]["max_error_px"], 12)
                for k, v in ref.items():
                    if k != "slot":
                        self.assertEqual(ticket[k], v)
        self.assertEqual(fixed_practice.schedule(), old)

    def test_no_guess_without_the_selector(self):
        blank = np.zeros((720, 1280, 3), dtype=np.uint8)
        for dest in [(739, 516), (1, 1)]:
            with self.assertRaises(ValueError):
                edge_trial.measure(blank, dest)

    def test_stale_action_cannot_inherit_next_receipt(self):
        action = {"type": "deploy", "operator": "讯使", "tile": [1, 3], "direction": "up"}
        events = [
            {"event": "decision", "action": action, "t_ms": 20, "image": "001-view.png"},
            {"event": "stale"},
            {"event": "decision", "action": action, "t_ms": 100, "image": "003-view.png"},
            {"event": "dispatch", "t_ms": 110, "kind": "swipe", "params": [1, 2, 3, 4, 1500]},
            {"event": "receipt", "t_ms": 120, "image": "005-feedback.png", "after": {}, "ok": True},
        ]
        first, second = action_walk.steps(events)
        self.assertFalse(first["ok"])
        self.assertIsNone(first["feedback"])
        self.assertEqual(first["status"], "旧指令作废")
        self.assertTrue(second["ok"])
        self.assertEqual(len(second["operations"]), 1)

    def test_script_wait_visible(self):
        item = list(
            action_walk.steps(
                [
                    {
                        "event": "fixed_step",
                        "image": "008-view.png",
                        "t_ms": 75,
                        "step": 0,
                        "action": None,
                    }
                ]
            )
        )[0]
        self.assertEqual(item["status"], "等待")
        self.assertEqual(item["calls"], 0)
        self.assertFalse(item["ok"])
