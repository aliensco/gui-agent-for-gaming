import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from ark.film import PHASES, arrow, gestures, read_marks, visible


class FilmTests(unittest.TestCase):
    def test_log_preserves_gesture_times_without_assigning_visual_labels(self):
        events = [
            dict(event="recording", t_ms=320),
            dict(
                event="decision",
                response=dict(pick=1),
                context=dict(choices=[dict(operator="甲", tile="2,4", direction="up")]),
            ),
        ]
        for t, reason in ((800, "place-甲"), (3000, "direction-up")):
            events += [
                dict(event="dispatch", t_ms=t, kind="swipe", reason=reason, params=[1, 2, 3, 4, 5]),
                dict(event="returned", t_ms=t + 500, kind="swipe", reason=reason),
            ]
        start, pairs = gestures(events)
        self.assertEqual((start, pairs[0]["place"]["sent_ms"]), (320, 480))
        self.assertEqual(pairs[0]["face"]["returned_ms"], 3180)
        self.assertNotIn("visual", pairs[0])
        with self.assertRaises(ValueError):
            gestures(events[:-1])
        events[-1]["reason"] = "direction-right"
        with self.assertRaises(ValueError):
            gestures(events)

    @patch("ark.film.cv2.VideoCapture")
    def test_variable_pts_and_missing_frame(self, capture):
        for target in (351, 67):
            cap = Mock()
            cap.grab.side_effect = [True, True, True, False]
            cap.get.side_effect = [0, 33.3, 351.2]
            cap.retrieve.return_value = True, "frame"
            capture.return_value = cap
            if target == 351:
                found, timeline = read_marks("placeholder", {target})
                self.assertEqual(found, {351: (2, "frame")})
                self.assertEqual(timeline, [0, 33, 351])
            else:
                with self.assertRaisesRegex(ValueError, "Missing"):
                    read_marks("placeholder", {target})
            cap.release.assert_called_once()

    def test_bar_detection_can_disagree_with_expected_tile(self):
        frames = {k: np.zeros((720, 1280, 3), np.uint8) for k in PHASES}
        frames["after"][457:462, 370:452] = (255, 205, 35)
        measured = visible(frames, (439, 442))
        self.assertEqual(measured["observed_tile"], [3, 4])
        self.assertIsNone(measured["arrow"])
        self.assertFalse(measured["selector"]["visible"])
        self.assertFalse(measured["drag_overlay"])
        frames["after"][360:365, 274:356] = (255, 205, 35)
        self.assertIsNone(visible(frames, (439, 442))["observed_tile"])

    def test_ambiguous_arrow_is_unknown(self):
        image = np.zeros((720, 1280, 3), np.uint8)
        for n, vertices in enumerate(
            ([(630, 320), (675, 360), (630, 400)], [(410, 180), (450, 140), (490, 180)])
        ):
            cv2.polylines(image, [np.array(vertices, np.int32)], False, (255, 255, 255), 10)
            result = arrow(image, (450, 360))
            if n == 0:
                self.assertEqual(result["direction"], "right")
            else:
                self.assertIsNone(result)
