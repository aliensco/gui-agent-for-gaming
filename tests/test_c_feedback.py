import unittest
from importlib.util import find_spec
from threading import Event, RLock
from unittest.mock import Mock, patch


@unittest.skipUnless(find_spec("cv2"), "optional GUI dependencies")
class VisualFeedback(unittest.TestCase):
    def setUp(self):
        import numpy as np

        self.before = np.zeros((90, 160, 3), dtype=np.uint8)
        self.panel = self.before.copy()
        self.panel[20:70, 30:120] = 200
        self.rec = Mock(stop=Event(), lock=RLock())
        self.enterContext(patch("environment.bluestacks.client.sleep"))

    def test_delayed_popup(self):
        from environment.bluestacks.client import wait_for_feedback

        self.rec.window.grab.side_effect = [self.before] * 3 + [self.panel] * 3
        self.assertEqual(wait_for_feedback(self.rec, self.before), "settled")
        self.assertEqual(self.rec.window.grab.call_count, 6)

    def test_running_animation_bounded(self):
        from environment.bluestacks.client import wait_for_feedback

        self.rec.window.grab.side_effect = [self.panel, self.before] * 5
        self.assertEqual(wait_for_feedback(self.rec, self.before), "moving")
        self.assertEqual(self.rec.window.grab.call_count, 9)

    def test_spinner_only(self):
        from environment.bluestacks.client import wait_for_feedback

        spinner = self.before.copy()
        spinner[:5, :5] = 255
        self.rec.window.grab.return_value = spinner
        self.assertEqual(wait_for_feedback(self.rec, self.before), "unchanged")

    def test_guard_latches(self):
        from environment.bluestacks.agent import monitor_input

        self.rec.window.guard.side_effect = RuntimeError("lost focus")
        monitor_input(self.rec)
        self.assertTrue(self.rec.stop.is_set())
        self.rec.log.assert_called_once_with("guard_stop", reason="lost focus")
