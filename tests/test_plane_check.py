import math
import unittest

from ark.plane_check import CHECK, FIT, apply, estimate


class PlaneTest(unittest.TestCase):
    def test_control_points_are_not_checkpoints(self):
        self.assertFalse({p[:2] for p in FIT} & {p[:2] for p in CHECK})
        h = estimate(FIT)
        for x, y, u, v in FIT:
            self.assertLess(math.dist(apply(h, x, y), (u, v)), 1e-4)
        self.assertEqual(len(CHECK), 11)
        self.assertTrue(all(math.isfinite(a) for p in CHECK for a in apply(h, *p[:2])))

    def test_degenerate_points(self):
        with self.assertRaises((ValueError, RuntimeError)):
            estimate([FIT[0]] * 4)
