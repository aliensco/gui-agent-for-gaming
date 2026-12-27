import unittest

import cv2
import numpy as np

from ark.arrow_shape import DIRECTIONS, NORMALS, detect


class ArrowShapeTest(unittest.TestCase):
    def setUp(self):
        self.image = np.zeros((720, 1280, 3), np.uint8)
        self.corners = np.array([(563, 30), (343, 237), (595, 443), (840, 205)])
        cv2.polylines(self.image, [self.corners.astype(np.int32)], True, (255, 255, 255), 2)

    def draw(self, index, both=True):
        apex = self.corners[index] + 18 * NORMALS[index]
        for offset in (-1, 1) if both else (-1,):
            delta = self.corners[(index + offset) % 4] - self.corners[index]
            end = apex + np.rint(55 * delta / np.linalg.norm(delta)).astype(int)
            cv2.line(self.image, apex, end, (245, 245, 245), 9)

    def test_four_directions_from_shuffled_corners_including_top(self):
        for i, expected in enumerate(DIRECTIONS):
            with self.subTest(direction=expected):
                self.setUp()
                self.draw(i)
                result = detect(self.image, self.corners[[2, 0, 3, 1]])
                self.assertEqual(result["direction"], expected)
                self.assertEqual(len(result["box"]), 4)

    def test_thin_diamond_and_single_arm_are_insufficient(self):
        self.assertIsNone(detect(self.image, self.corners))
        self.draw(2, both=False)
        self.assertIsNone(detect(self.image, self.corners))

    def test_large_white_flash_is_not_a_chevron(self):
        cv2.circle(self.image, tuple(self.corners[3]), 85, (255, 255, 255), -1)
        self.assertIsNone(detect(self.image, self.corners))

    def test_two_directions_are_ambiguous(self):
        self.draw(2)
        self.draw(3)
        self.assertIsNone(detect(self.image, self.corners))

    def test_bad_geometry_or_unsupported_resolution(self):
        self.assertIsNone(detect(self.image, [[0, 0]] * 4))
        self.assertIsNone(detect(self.image, np.full((4, 2), np.nan)))
        self.assertIsNone(detect(self.image, None))
        with self.assertRaises(ValueError):
            detect(self.image[:600], self.corners)
