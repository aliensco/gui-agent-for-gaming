import math
import unittest

import cv2
import numpy as np

from ark.clip_geometry import estimate


class ClipGeometryTest(unittest.TestCase):
    def setUp(self):
        self.dark = np.zeros((720, 1280, 3), np.uint8)

    def test_refuses_incomplete_evidence(self):
        with self.assertRaises(ValueError):
            estimate(self.dark[20:])
        self.assertIsNone(estimate(self.dark))
        pts = np.int32([[240, 300], [500, 80], [750, 300], [500, 520]])
        cv2.polylines(self.dark, [pts], False, (255, 255, 255), 3)
        self.assertIsNone(estimate(self.dark))
        cv2.fillConvexPoly(self.dark, pts, (255, 255, 255))
        self.assertIsNone(estimate(self.dark))

    def test_right_and_bottom_border(self):
        for x, y in [(1050, 270), (740, 550), (500, 340)]:
            with self.subTest(center=(x, y)):
                points = np.int32([(x, y - 225), (x + 260, y), (x, y + 225), (x - 260, y)])
                img = cv2.polylines(self.dark.copy(), [points], True, (255, 255, 255), 3)
                detected = estimate(img)
                self.assertIsNotNone(detected)
                self.assertEqual(detected["clipped"], x != 500)
                self.assertLess(math.dist(detected["center"], (x, y)), 2)
