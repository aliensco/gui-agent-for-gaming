"""静态地图与小尺寸色块测试。无需截图、设备、原始 Tile Pos 缓存或网络。"""

import unittest
from unittest.mock import patch

import numpy as np

from ark import round2_maps as maps
from ark import transfer_map


class Round2MapTests(unittest.TestCase):
    def test_site_selection_and_distinct_tradeoffs(self):
        self.assertEqual(len(maps.MAPS), 17)
        self.assertEqual(sum(maps.validate(s) for s in maps.MAPS), 168)
        for stage, (width, blue, red) in maps.MAPS.items():
            with self.subTest(stage=stage):
                self.assertTrue(blue)
                self.assertEqual(bool(red), stage != "2-9")
                self.assertFalse(set(red) & set(maps.AUXILIARY_STARTS.get(stage, ())))
                self.assertTrue(all(len(row) == width for row in maps.TERRAIN[stage]))
                ground, high, description = maps.EXTRA_SITES[stage]
                self.assertIn("蓝门", description)
                self.assertTrue(3 <= len(high) <= 5)
                if stage == "2-2":
                    self.assertEqual(
                        ground,
                        [
                            (1, 1, "left"),
                            (4, 3, "left"),
                            (6, 2, "up"),
                            (7, 2, "left"),
                            (7, 3, "left"),
                            (7, 4, "down"),
                        ],
                    )
                else:
                    self.assertTrue(3 <= len(ground) <= 5)
                a, b = maps.TRADEOFFS[stage]
                self.assertTrue({a, b} <= {(x, y) for x, y, _ in ground})

                def blue_distance(point):
                    return min(abs(point[0] - x) + abs(point[1] - y) for x, y in blue)

                self.assertGreater(blue_distance(a), blue_distance(b))

    def test_cameras_and_coordinates(self):
        self.assertEqual(
            maps.MAPS["3-1"], (11, ((10, 2), (10, 3), (10, 4)), ((0, 2), (0, 3), (0, 4)))
        )
        self.assertEqual(maps.MAPS["3-2"], (11, ((6, 0), (10, 2)), ((0, 1), (2, 7))))
        self.assertEqual(maps.MAPS["3-4"][1], ((4, 0), (5, 0)))
        self.assertEqual(len(maps.MAPS["3-4"][2]), 6)
        self.assertEqual(maps.AIR_STARTS, {"2-10": ((1, 0),), "3-3": ((10, 2),)})
        self.assertEqual(maps.center("2-5", 4, 3), (589, 278))
        self.assertEqual(maps.center("2-5", 3, 4, True, True), (578, 358))
        self.assertEqual(maps.center("2-6", 5, 3), (640, 284))
        self.assertEqual(maps.center("3-2", 6, 1, True), (802, 135))
        self.assertEqual(maps.center("3-2", 2, 7), (257, 698))
        self.assertEqual(maps.center("2-8", 5, 3), (640, 323))
        for side in (True, False):
            for high in (True, False):
                self.assertEqual(
                    maps.center("3-1", 2, 2, side, high),
                    transfer_map.center("1-7", 2, 2, side, high),
                )
        with self.assertRaises(ValueError):
            maps.center("3-1", 2, 7)
        with self.assertRaises(ValueError):
            maps.center("3-2", 11, 4)
        with self.assertRaises(ValueError):
            maps.center("unknown", 0, 0)

    def test_bad_site_and_wrong_input(self):
        slots, high, info = maps.EXTRA_SITES["2-2"]
        with patch.dict(maps.EXTRA_SITES, {"2-2": (slots[:-1], high, info)}):
            with self.assertRaises(ValueError):
                maps.validate("2-2")
        _, high, description = maps.EXTRA_SITES["2-5"]
        with patch.dict(maps.EXTRA_SITES, {"2-5": ([(0, 1, "right")] * 4, high, description)}):
            with self.assertRaises(ValueError):
                maps.validate("2-5")
        with self.assertRaises(ValueError):
            maps.validate("2-5", dict(code="3-1"))
        with self.assertRaises(ValueError):
            maps.anchors("3-2", np.zeros((20, 32, 3), np.uint8))

    def test_front_road_and_block_site_are_distinct(self):
        exceptions = {
            (stage, *site)
            for stage, (ground, high, _) in maps.EXTRA_SITES.items()
            for site in ground + high
            if not maps.faces_road(stage, *site)
        }
        self.assertEqual(exceptions, {("2-2", 7, 3, "left")})
        slots, high, info = maps.EXTRA_SITES["2-2"]
        wrong = [(1, 1, "up"), *slots[1:]]
        with patch.dict(maps.EXTRA_SITES, {"2-2": (wrong, high, info)}):
            with self.assertRaises(ValueError):
                maps.validate("2-2")

    def test_regular_door_colours_and_health_bar(self):
        im = np.zeros((720, 1280, 3), np.uint8)
        for stage in maps.SUGGESTED.values():
            im.fill(0)
            _, blue, red = maps.MAPS[stage]
            x, y = maps.center(stage, *blue[-1])
            im[y - 32 : y - 8, x - 12 : x + 12] = (235, 180, 25)
            self.assertFalse(maps.anchors(stage, im)["map_ok"])
            x, y = maps.center(stage, *red[0])
            im[y - 32 : y - 8, x - 12 : x + 12] = (55, 60, 210)
            self.assertTrue(maps.anchors(stage, im)["map_ok"])
            self.assertFalse(maps.anchors("2-9", im)["map_ok"])
            for high in (False, True):
                x, y, _ = maps.EXTRA_SITES[stage][high][0]
                u, v = maps.center(stage, x, y, high=high)
                self.assertFalse(maps.locate(stage, im, (x, y), high))
                im[v + 34 : v + 39, u - 29 : u + 30] = (225, 190, 110)
                self.assertTrue(maps.locate(stage, im, (x, y), high))
