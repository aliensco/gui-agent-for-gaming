"""Regression receipts from specific trials. No device or model calls."""

import hashlib
import unittest
from pathlib import Path

import cv2
import numpy as np

from ark.edge_face import edge_face
from ark.transfer import result_score, scene
from ark.transfer_map import locate
from ark.transfer_vision import practice, read_hud


def load(name):
    return cv2.imdecode(np.frombuffer((Path("runs") / name).read_bytes(), np.uint8), 1)


@unittest.skipUnless(Path("runs/ark-p16b/014-feedback.png").is_file(), "使用配套验证材料")
class TransferTests(unittest.TestCase):
    def test_target_requires_new_evidence(self):
        for stem, frame, tile, high in [
            ("012", 14, (3, 3), False),
            ("017", 19, (5, 3), False),
            ("023", 25, (4, 2), True),
            ("036", 38, (5, 4), True),
        ]:
            before = load(f"ark-p16b/{stem}-pre-drop.png")
            after = load(f"ark-p16b/{frame:03}-feedback.png")
            self.assertFalse(locate("1-6", before, tile, high))
            self.assertTrue(locate("1-6", after, tile, high))
            self.assertEqual(read_hud(before)["slots"] - read_hud(after)["slots"], 1)
            self.assertTrue(practice(after))

    def test_first_failed_request(self):
        im = load("ark-p16/013-selector.png")
        self.assertTrue(practice(im))
        self.assertFalse(locate("1-6", im, [3, 3], False))
        self.assertEqual(read_hud(im)["slots"], 10)
        self.assertLess(result_score(load("ark-p16/020-transition.png")), 0.77)

    def test_formation_and_failure_rejected(self):
        for filename in ("ark-p16/001-before.png", "ark-p16/020-transition.png"):
            self.assertIsNone(scene("1-6", load(filename), [], hashlib.sha256(b"").hexdigest()))

    @unittest.skipUnless(Path("runs/ark-p18/019-selector.png").is_file(), "需要补测选向图")
    def test_edge_on_real_frame(self):
        im = load("ark-p18/019-selector.png")
        self.assertFalse(practice(im))
        self.assertTrue(edge_face(im, (429, 536))["aligned"])
        self.assertFalse(edge_face(im, (529, 536))["aligned"])
        self.assertTrue(locate("1-8", load("ark-p18/after-resume.png"), (2, 5), False))
