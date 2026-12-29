"""合成选向框和 HUD 负例，离线复核两组旧、新判据。"""

import unittest

import cv2
import numpy as np

from ark import edge_face
from evolution.d_placement import confirmed_exchange, extended_face, extended_selectors, slot_proof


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

    def test_no_credit_after_a_broken_sequence(self):
        before = dict(cost=26, slots=3, life=5, kills=15, total=54)
        held = dict(before, cost=1, slots=2)
        proof = slot_proof(before, held, held, 25, absent=True)
        previous = False
        confirmed = []
        for visible in (True, False, True, True):
            previous, ok = confirmed_exchange(
                proof,
                before,
                held,
                dict(before, cost=2, kills=16),
                absent=True,
                located=visible,
                playing=True,
                previous=previous,
            )
            confirmed.append(ok)
        self.assertEqual(confirmed, [False, False, False, True])

    def test_paused_exchange_needs_two_held_and_two_running_frames(self):

        before = dict(cost=26, slots=3, life=5, kills=15, total=54)
        after = dict(before, cost=1, slots=2)
        self.assertTrue(slot_proof(before, after, after, 25, absent=True))
        for key, new in [("slots", 3), ("cost", 2), ("kills", 16), ("total", None), ("life", 4)]:
            with self.subTest(key=key):
                mutated = dict(after, **{key: new})
                self.assertFalse(slot_proof(before, mutated, mutated, 25, absent=True))
                self.assertFalse(slot_proof(before, after, mutated, 25, absent=True))
        self.assertFalse(slot_proof(before, after, after, 25, absent=False))
        now = dict(before, cost=2, kills=16)
        flags = dict(absent=True, located=True, playing=True, previous=True)
        self.assertEqual(confirmed_exchange(True, before, after, now, **flags), (True, True))
        for key in flags:
            self.assertFalse(
                confirmed_exchange(True, before, after, now, **dict(flags, **{key: False}))[1]
            )
        self.assertFalse(confirmed_exchange(False, before, after, now, **flags)[1])
        for key, new in [("slots", 4), ("cost", 13), ("total", 12), ("life", 4), ("kills", None)]:
            self.assertFalse(
                confirmed_exchange(True, before, after, dict(now, **{key: new}), **flags)[1]
            )
