"""只做本地图像复核。没有私人帧的环境仍可测试几何边界。"""

import unittest
from pathlib import Path

import cv2
import numpy as np

from ark.round2_face import safe_face


class Round2FaceTests(unittest.TestCase):
    def local(self, name):
        path = Path(__file__).resolve().parents[1] / "data" / "round2-pilots" / name
        if not path.is_file():
            self.skipTest("需要本机试验图")
        return cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)

    def test_actual_large_selector(self):
        result = safe_face(self.local("p4/020-selector.png"), (946, 403))
        self.assertTrue(result["aligned"])
        self.assertEqual(result["limit_px"], 32)
        self.assertLess(result["offset_px"], 16)
        np.testing.assert_allclose(result["midpoint"], [959, 400], atol=3)

    def test_actual_neighbor_and_battle(self):
        result = safe_face(self.local("p3/014-selector.png"), (584, 204))
        self.assertFalse(result["aligned"])
        self.assertGreater(result["offset_px"], 70)
        for name in ("p3/008-view.png", "p4/018-view.png"):
            with self.assertRaises(ValueError):
                safe_face(self.local(name), (584, 204))

    def test_exact_boundaries_missing_or_multiple_frames(self):
        im = np.zeros((720, 1280, 3), np.uint8)
        p = np.array([[300, 150], [545, 360], [300, 570], [55, 360]], np.int32)
        white = (255, 255, 255)
        cv2.polylines(im, [p], True, white, 3)
        self.assertTrue(safe_face(im, (332, 360))["aligned"])
        self.assertFalse(safe_face(im, (332, 361))["aligned"])
        cv2.polylines(im, [p + [650, 0]], True, white, 3)
        with self.assertRaises(ValueError):
            safe_face(im, (300, 360))
        im.fill(0)
        cv2.fillConvexPoly(im, p, white)
        with self.assertRaises(ValueError):
            safe_face(im, (300, 360))
        im.fill(0)
        cv2.polylines(im, [p], False, white, 3)
        with self.assertRaises(ValueError):
            safe_face(im, (300, 360))
        with self.assertRaises(ValueError):
            safe_face(im[:200], (300, 360))
