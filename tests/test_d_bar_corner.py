"""原始选向截图回归。旧路径不开新开关时应继续拒绝，误点不能放行。"""

import csv
import hashlib
import unittest
from pathlib import Path

import cv2
import numpy as np

from ark import edge_face
from evolution.d_bar_corner import bar_corner
from evolution.d_placement import extended_face, extended_selectors
from evolution.d_placement_audit import check

DOC = Path(__file__).resolve().parents[1] / "docs" / "d-vision"
TARGET = (1081, 495)


def real(name):
    return cv2.imread(str(DOC / "figures" / ("bar-" + name + ".png")))


class BarCorner(unittest.TestCase):
    def test_optional_and_same_tolerance(self):
        for name in ("stopped", "held"):
            im = real(name)
            self.assertFalse(check(im, TARGET, extended_face).get("aligned"))
            with self.assertRaises(ValueError):
                extended_face(im, TARGET, wide=True)
            with extended_selectors(wide=True, bar_corner=True):
                out = edge_face.edge_face(im, TARGET)
                self.assertEqual(out["reconstructed"], "bar_corner")
                self.assertEqual(out["limit_px"], 32)
                self.assertAlmostEqual(out["offset_px"], 21.842, delta=0.1)
                self.assertTrue(out["aligned"])
                for dx, dy in [(0, 85), (0, -85), (85, 0), (-85, 0)]:
                    self.assertFalse(
                        check(im, (1081 + dx, 495 + dy), edge_face.edge_face).get("aligned")
                    )
            self.assertFalse(extended_face(im, (1081, 540), wide=True, bar_corner=True)["aligned"])

    def test_requires_independent_sides_and_bar(self):
        base = real("held")
        for mask in (np.s_[716:719, :], np.s_[:, -1], np.s_[-1, :], np.s_[:420, 760:1170]):
            image = base.copy()
            image[mask] = 0
            with self.assertRaises(ValueError):
                bar_corner(image, TARGET)
        with self.assertRaises(ValueError):
            bar_corner(real("landed"), TARGET)

    def test_audit_and_sources(self):
        with (DOC / "placement-bar.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len({r["sha256"] for r in rows}), len(rows))
        self.assertTrue(
            all(r["shifted"] == "0" and int(r["before"]) <= int(r["after"]) for r in rows)
        )
        gained = {r["sha256"] for r in rows if r["before"] != r["after"]}
        self.assertEqual(len(gained), 4)
        for file in ("bar-stopped.png", "bar-held.png"):
            self.assertIn(hashlib.sha256((DOC / "figures" / file).read_bytes()).hexdigest(), gained)
