import math
import unittest
from copy import deepcopy

from vision.geometry import Geometry


def calibration():
    # 五个控制点。验收坐标在测试中独立计算，不作为拟合输入。
    points = [(0, 0), (6, 0), (6, 4), (0, 4), (3, 2)]
    views = {
        view: {
            layer: [[x, y, 70 + x * 40 + pan, 75 + y * 30 - dz] for x, y in points]
            for layer, dz in (("ground", 0), ("high", 14))
        }
        for view, pan in (("battle", 0), ("drag", -15), ("direction", 20))
    }
    return {
        "revision": "map-1",
        "size": [400, 270],
        "grid": [6, 4],
        "tiles": {"ground": [[1, 1], [5, 3]], "high": [[4, 2]]},
        "views": views,
    }


class GeometryTests(unittest.TestCase):
    def setUp(self):
        self.config = calibration()
        self.geo = Geometry(self.config)

    def test_views_and_heights(self):
        for view, x in (("battle", 130), ("drag", 115), ("direction", 150)):
            with self.subTest(view=view):
                version = self.geo.calibration_id(view)
                self.assertEqual(self.geo.grid_center(version, [1, 1]), [x, 120])
                self.assertEqual(self.geo.grid_center(version, [4, 2]), [x + 120, 136])
                self.assertLess(self.geo.fit_errors[view]["ground"], 1e-6)
                self.assertIn((3, 2), self.geo.control_points[view, "high"])
                self.assertNotIn((4.5, 2.5), self.geo.control_points[view, "high"])
                self.assertAlmostEqual(self.geo.cell_width(view, [4, 2]), 40)
        self.assertEqual(
            self.geo.polygon("battle", [4, 2]),
            [[230, 121], [270, 121], [270, 151], [230, 151]],
        )

    def test_perspective_projective_center(self):
        # 不能以投影四角的均值替代格心投影。
        def xy(u, v):
            return [(60 + 46 * u) / (1 + 0.065 * v), (50 + 55 * v) / (1 + 0.065 * v)]

        self.config["views"]["drag"]["ground"] = [
            [u, v, *xy(u, v)] for u, v in [(0, 0), (6, 0), (6, 4), (0, 4)]
        ]
        geo = Geometry(self.config)
        observed = xy(5.5, 3.5)
        self.assertLess(math.dist(geo.project("drag", "ground", [5.5, 3.5]), observed), 1e-4)
        self.assertEqual(
            geo.grid_center(geo.calibration_id("drag"), [5, 3]), list(map(round, observed))
        )
        self.assertAlmostEqual(geo.cell_width("drag", [5, 3]), 46 / (1 + 0.065 * 3.5), 4)

    def test_holdout_strict_threshold(self):
        for observed, accepted in [([136, 127], True), ([136, 128], False), ([141, 120], False)]:
            stats = self.geo.measure("battle", [1, 1], observed)
            self.assertEqual(stats["passed"], accepted)
            self.assertAlmostEqual(stats["error_cells"], math.dist(observed, [130, 120]) / 40)

    def test_id_bound_to_geometry_only(self):
        old = self.geo.calibration_id("battle")
        self.assertNotEqual(old, self.geo.calibration_id("drag"))
        self.config["holdout"] = {"observed": [10, 20]}
        self.assertEqual(old, Geometry(self.config).calibration_id("battle"))
        shifted = deepcopy(self.config["views"])
        shifted["drag"]["high"][0][2] += 1
        for changes in ({"revision": "v2"}, {"size": [401, 270]}, {"views": shifted}):
            changed = Geometry({**self.config, **changes})
            with self.assertRaises(ValueError):
                changed.grid_center(old, [1, 1])

    def test_reject_invalid_points(self):
        invalid = [
            [],
            [[i, i, i, i] for i in range(4)],
            [[i, i, i, i] for i in range(3)] + [[0, 1, 0, 1]],
            [[i, 0, 20 + i * 10, 20] for i in range(4)] + [[0, 1, 20, 30]],
            [[0, 0, 1, 1]] * 4,
            [[0, 0, 0, 0], [0, 4, 4, 0], [6, 4, 6, 0], [6, 0, 8, 0]],
            [[0, 0, 50, 10], [6, 0, 10, 10], [0, 4, 50, 60], [6, 4, 10, 60]],
        ]
        for corrupted in ([-1, 1, 80, 80], [1, 1, math.nan, 80], [1, 1, 320, 220]):
            invalid.append(self.config["views"]["drag"]["high"][:4] + [corrupted])
        for points in invalid:
            with self.subTest(points=points), self.assertRaises(ValueError):
                self.config["views"]["drag"]["high"] = points
                Geometry(self.config)

    def test_bad_request(self):
        version = self.geo.calibration_id("battle")
        for tile in ([0, 0], [-1, 0], [6, 2], [1.0, 1], [True, 1], [1], None):
            with self.subTest(tile=tile), self.assertRaises(ValueError):
                self.geo.grid_center(version, tile)
        with self.assertRaises(ValueError):
            self.geo.grid_center("expired", [1, 1])
        with self.assertRaises(ValueError):
            self.geo.calibration_id("settlement")
        with self.assertRaises(ValueError):
            self.geo.coverage([1, 1], [[1, 0]], "north")
        with self.assertRaises(ValueError):
            self.geo.project("battle", "high", [6.1, 3])
        self.config["tiles"]["high"].append([1, 1])
        with self.assertRaises(ValueError):
            Geometry(self.config)

    def test_rotations_boundaries_and_non_deployable(self):
        template = [[1, 0], [1, -1], [1, -1]]
        for direction, expected in {
            "right": [[2, 1], [2, 0]],
            "down": [[1, 2], [2, 2]],
            "left": [[0, 1], [0, 2]],
            "up": [[1, 0], [0, 0]],
        }.items():
            self.assertEqual(self.geo.coverage([1, 1], template, direction), expected)
        self.assertEqual(self.geo.coverage([5, 3], template, "right"), [])
