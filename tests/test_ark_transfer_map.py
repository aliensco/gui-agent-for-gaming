"""关卡迁移的离线几何与颜色边界测试。"""

import unittest
from pathlib import Path

import numpy as np

from ark.pilot import center as original
from ark.transfer_map import EXTRA_SITES, MAPS, anchors, center, locate
from vision.images import read_image

# 按静态 Tile Pos 的 buildableType 与 heightType 逐行转写。R/B 是起终点，
# . 与 ^ 分别是可部署道路和高台，# 与 o 分别为禁止格和不可部署的 floor。
TERRAIN = {
    "1-7": (
        "###########",
        "#^^^.....oR",
        "#^...^^^^##",
        "B..#.....oR",
        "#^...^^^^##",
        "#^^^.....oR",
        "###########",
    ),
    "2-1": (
        "###########",
        "R.......^^#",
        "#.^^^^...o#",
        "#.^R..^..oB",
        "#.^^..^..^#",
        "#.....^.###",
        "###########",
    ),
}


class TransferMapTests(unittest.TestCase):
    def setUp(self):
        self.im = np.zeros((720, 1280, 3), np.uint8)

    def test_geometry(self):
        for stage, width in (("1-6", 10), ("1-7", 11), ("1-8", 11), ("2-1", 11)):
            for side in (True, False):
                for high in (True, False):
                    for x, y in [(0, 1), (width - 1, 5), (4, 3)]:
                        expected = original(x + 0.5 * (11 - width), y, side, high)
                        self.assertEqual(center(stage, x, y, side, high), expected)
        self.assertEqual(center("1-6", 4, 3), (586, 329))

    def test_wrong_resolution_and_grid(self):
        with self.assertRaises(ValueError):
            center("1-6", 10, 1)
        with self.assertRaises(ValueError):
            center("2-2", 0, 0)
        with self.assertRaises(ValueError):
            anchors("1-8", self.im[:300])

    def test_extra_sites_match_terrain_and_side_swipes_fit(self):
        vectors = {"left": (-165, 0), "right": (165, 0), "up": (0, -165), "down": (0, 165)}
        for stage, rows in TERRAIN.items():
            width, exits, starts = MAPS[stage]
            self.assertTrue(all(len(row) == width for row in rows))
            for symbol, gates in [("B", exits), ("R", starts)]:
                detected = [
                    (x, y) for y, row in enumerate(rows) for x, t in enumerate(row) if t == symbol
                ]
                self.assertEqual(list(gates), detected)
            ground, high, _ = EXTRA_SITES[stage]
            self.assertEqual(len({(x, y) for x, y, _ in ground + high}), 4)
            for layer, marker in [(ground, "."), (high, "^")]:
                self.assertEqual(len(layer), 2)
                for x, y, direction in layer:
                    with self.subTest(stage=stage, tile=(x, y)):
                        self.assertEqual(rows[y][x], marker)
                        px, py = center(stage, x, y, side=True, high=marker == "^")
                        dx, dy = vectors[direction]
                        self.assertTrue(0 <= px + dx < 1280 and 0 <= py + dy < 720)
                        self.assertTrue(260 < px < 1020)

    def test_actual_1_7_anchors_and_feedback_do_not_match_2_1(self):
        folder = Path(__file__).resolve().parents[1] / "runs" / "ark-17-pilot"
        if not (folder / "026-view.png").is_file():
            self.skipTest("需本地 1-7 记录")
        previous = read_image(folder, "026-view.png")
        cases = [(31, (2, 3), False), (36, (1, 2), True), (41, (3, 4), False), (47, (1, 4), True)]
        for index, tile, high in cases:
            current = read_image(folder, f"{index:03d}-feedback.png")
            self.assertTrue(anchors("1-7", current)["map_ok"])
            self.assertFalse(anchors("2-1", current)["map_ok"])
            self.assertFalse(locate("1-7", previous, tile, high))
            self.assertTrue(locate("1-7", current, tile, high))
            if index == 41:
                self.assertFalse(locate("1-7", current, (2, 4), False))
            previous = current

    def test_gates_need_at_least_one_of_each(self):
        for stage, (_, blue, red) in MAPS.items():
            for side in (False, True):
                self.im.fill(0)
                x, y = center(stage, *blue[0], side)
                self.im[y - 50 : y - 30, x - 12 : x + 12] = (235, 180, 25)
                self.assertFalse(anchors(stage, self.im)["map_ok"])
                x, y = center(stage, *red[0], side)
                self.im[y - 50 : y - 30, x - 12 : x + 12] = (55, 60, 210)
                self.assertTrue(anchors(stage, self.im)["map_ok"])
                self.assertFalse(anchors("1-8" if stage == "1-6" else "1-6", self.im)["map_ok"])

    def test_length_position_and_color(self):
        for stage in MAPS:
            for high in (True, False):
                x, y = center(stage, 2, 2, high=high)
                for length, dx, dy, expected in [
                    (25, 24, 24, True),
                    (100, 0, 0, True),
                    (24, 0, 0, False),
                    (101, 0, 0, False),
                    (81, -25, 0, False),
                    (81, 0, 25, False),
                ]:
                    self.im.fill(0)
                    left = x + dx - length // 2
                    self.im[y + 34 + dy : y + 39 + dy, left : left + length] = (225, 190, 110)
                    self.assertEqual(locate(stage, self.im, "2,2", high), expected)
                    self.assertFalse(locate(stage, self.im, (3, 2), high))

    def test_library_on_existing_1_7_bar_pixels_only(self):
        # 仅用宽度相同的历史 1-7 截图检查生命条颜色及偏移。无法证明迁移关落地。
        folder = Path("runs/ark-17-pilot")
        before, after = folder / "028-pre-drop.png", folder / "031-feedback.png"
        if not (before.is_file() and after.is_file()):
            self.skipTest("需本地 1-7 记录")
        self.assertFalse(locate("1-8", read_image(folder, before.name), (2, 3), False))
        self.assertTrue(locate("1-8", read_image(folder, after.name), (2, 3), False))
