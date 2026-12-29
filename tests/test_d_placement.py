"""离线复核边缘选向框、偏格拒绝和异常退出。"""

import unittest

import cv2
import numpy as np

from ark import edge_face
from evolution.d_placement import extended_face, extended_selectors


def bottom():
    im = np.zeros((720, 1280, 3), np.uint8)
    cv2.polylines(
        im, [np.int32([[822, 258], [568, 511], [885, 806], [1156, 472]])], True, (255,) * 3, 3
    )
    return im


class Placement(unittest.TestCase):
    def test_clipped_selector(self):
        im = np.zeros((720, 1280, 3), np.uint8)
        with self.assertRaises(ValueError):
            extended_face(im, (1051, 187))
        cv2.polylines(
            im,
            [np.array([(1015, 12), (833, 189), (1109, 355), (1295, 138)])],
            True,
            (255, 255, 255),
            2,
        )
        self.assertTrue(extended_face(im, (1051, 187))["aligned"])
        self.assertFalse(extended_face(im, (1051, 310))["aligned"])

    def test_bottom_needs_a_single_continuous_frame(self):
        im = bottom()
        with self.assertRaises(ValueError):
            edge_face.edge_face(im, (849, 509))
        g = extended_face(im, (849, 509))
        self.assertEqual(g["reconstructed"], "near_bottom")
        self.assertEqual(g["limit_px"], 32)
        self.assertTrue(g["aligned"])
        self.assertFalse(extended_face(im, (940, 509))["aligned"])
        with self.assertRaises(ValueError):
            extended_face(im[:650], (849, 509))
        with self.assertRaises(ValueError):
            extended_face(im.astype(np.float32), (849, 509))
        im[620:670] = 0
        with self.assertRaises(ValueError):
            extended_face(im, (849, 509))
        multiple = np.maximum(bottom(), np.roll(bottom(), -545, axis=1))
        with self.assertRaises(ValueError):
            extended_face(multiple, (849, 509))

    def test_only_active_during_selected_run(self):
        original = edge_face.edge_face
        with self.assertRaisesRegex(RuntimeError, "中止"):
            with extended_selectors():
                self.assertTrue(edge_face.edge_face(bottom(), (849, 509))["aligned"])
                with self.assertRaises(ValueError), extended_selectors():
                    pass
                raise RuntimeError("中止")
        self.assertIs(edge_face.edge_face, original)
