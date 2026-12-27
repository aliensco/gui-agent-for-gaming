"""只读复核已存的选向图。替换设备、计时、录像与日志，不构造真实会话。"""

import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np

from ark.pilot import HIGH, LOAD_SECONDS, PLAN_SECONDS, Pilot, center, face_geometry
from vision.images import read_image

SOURCE = Path(__file__).resolve().parents[1] / "runs" / "ark-17-pilot"


def fake():
    pilot = object.__new__(Pilot)
    pilot.halt = threading.Event()
    pilot.ticket = pilot.held = pilot.proc = None
    pilot.fresh, pilot.used, pilot.actions = 0, set(), []
    pilot._send, pilot.log, pilot.record, pilot.shot = Mock(), Mock(), Mock(), Mock()
    pilot.ref = Mock()
    pilot.ref.read_bytes.return_value = cv2.imencode(".png", np.zeros((8, 8, 3), np.uint8))[
        1
    ].tobytes()
    return pilot


class GuardTests(unittest.TestCase):
    def test_empty_or_rectangle_is_not_a_diamond(self):
        image = np.zeros((720, 1280, 3), np.uint8)
        with self.assertRaisesRegex(ValueError, "菱形"):
            face_geometry(image, (450, 350))
        cv2.rectangle(image, (300, 200), (600, 500), (255, 255, 255), 3)
        with self.assertRaisesRegex(ValueError, "菱形"):
            face_geometry(image, (450, 350))

    def test_expired_or_rejected_ticket_is_consumed(self):
        for age in (PLAN_SECONDS + 1, 1):
            with self.subTest(age=age):
                p = fake()
                p.ticket = ({"x": 160}, np.zeros((720, 1280, 3), np.uint8), 0)
                p.shot.return_value = np.full((720, 1280, 3), 255, np.uint8)
                with (
                    patch("ark.pilot.time.monotonic", return_value=age),
                    patch("ark.pilot.anchors", return_value={"map_ok": True}),
                ):
                    with self.assertRaisesRegex(ValueError, "过期|卡片已变化"):
                        p.place()
                self.assertIsNone(p.ticket)
                with self.assertRaisesRegex(ValueError, "缺少提案"):
                    p.place()
                p._send.assert_not_called()

    def test_failed_replan_clears_old_choice(self):
        p = fake()
        p.ticket = object()
        p.shot.side_effect = ValueError("场景变化")
        with self.assertRaisesRegex(ValueError, "场景变化"):
            p.decide([])
        self.assertIsNone(p.ticket)
        p._send.assert_not_called()

    def test_startup_waits_past_22_polls_and_stops_on_deadline(self):
        for ready in (True, False):
            p = fake()
            tick = [0.0]

            def advance(seconds):
                tick[0] += seconds

            def anchors(_):
                return dict(map_ok=ready and tick[0] >= 26, white=400)

            with (
                self.subTest(ready=ready),
                patch("ark.pilot.time.monotonic", side_effect=lambda: tick[0]),
                patch("ark.pilot.time.sleep", side_effect=advance),
                patch("ark.pilot.compare", return_value={"matches_reference": True}),
                patch("ark.pilot.anchors", side_effect=anchors),
            ):
                if ready:
                    p.begin()
                    self.assertFalse(p.halt.is_set())
                    self.assertEqual(p._send.call_count, 2)
                    self.assertEqual(p._send.call_args.args[-1], "pause_calibration")
                else:
                    with self.assertRaisesRegex(ValueError, "超时"):
                        p.begin()
                    self.assertTrue(p.halt.is_set())
                    self.assertGreaterEqual(tick[0], LOAD_SECONDS)
                    self.assertEqual(p._send.call_count, 1)
                self.assertGreater(p.shot.call_count, 22)

    @unittest.skipUnless((SOURCE / "030-pre-face.png").is_file(), "缺少 1-7 原始选向图")
    def test_pre_face_real_frames_refuse_only_misaligned_third_swipe(self):
        cases = [
            (30, "山", (2, 3), "up", True),
            (35, "能天使", (1, 2), "right", True),
            (40, "煌", (2, 4), "right", False),
            (46, "艾雅法拉", (1, 4), "right", True),
        ]
        for number, name, tile, direction, aligned in cases:
            with self.subTest(number=number), patch("ark.pilot.time.sleep"):
                p = fake()
                target = center(*tile, side=True, high=name in HIGH)
                action = dict(operator=name, tile=",".join(map(str, tile)), direction=direction)
                p.held = (action, target)
                p.shot.return_value = read_image(SOURCE, f"{number:03d}-pre-face.png")
                if aligned:
                    p.face()
                    p._send.assert_called_once()
                    self.assertEqual(p.actions, [action])
                    self.assertFalse(p.halt.is_set())
                else:
                    with self.assertRaisesRegex(ValueError, "中心偏离"):
                        p.face()
                    self.assertTrue(p.halt.is_set())
                    with self.assertRaisesRegex(ValueError, "缺少部署"):
                        p.face()
                    p._send.assert_not_called()
                    self.assertFalse(p.actions)
                self.assertEqual(p.log.call_args.kwargs["aligned"], aligned)
                self.assertIsNone(p.held)
