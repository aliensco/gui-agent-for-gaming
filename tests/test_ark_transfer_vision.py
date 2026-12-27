"""固定编队、首轮费用与普通战斗视角。仅读取已存的 1-7 截图。"""

import unittest

import numpy as np

from ark import real_digits
from ark.transfer_vision import SOURCE, cards, practice, read_hud
from vision.images import read_image

PRICES = {
    "山": 10,
    "风笛": 12,
    "能天使": 13,
    "夜莺": 18,
    "棘刺": 19,
    "艾雅法拉": 20,
    "塞雷娅": 22,
    "煌": 23,
}


@unittest.skipUnless((SOURCE / "026-view.png").exists(), "缺少 1-7 演习截图")
class VisionTests(unittest.TestCase):
    def test_all_captured_normal_views_and_card_reordering(self):
        images = {int(f.name[:3]): f.name for f in SOURCE.glob("0??-*.png")}
        labels = real_digits.TRAIN | real_digits.TEST
        deployed = [(31, "山"), (36, "能天使"), (41, "煌"), (47, "艾雅法拉")]
        for number in range(26, 50):
            with self.subTest(frame=number):
                filename = images[number]
                im = read_image(SOURCE, filename)
                normal = filename in labels
                self.assertEqual(practice(im), normal)
                if not normal:
                    continue
                hud = read_hud(im)
                self.assertEqual(hud, dict(zip(real_digits.FIELDS, labels[filename], strict=True)))
                seen = cards(im, hud["cost"])
                absent = {n for frame, n in deployed if number >= frame}
                self.assertEqual([r["name"] for r in seen], [n for n in PRICES if n not in absent])
                for row in seen:
                    self.assertEqual(row["cost"], PRICES[row["name"]])
                    self.assertEqual(row["available"], row["cost"] <= hud["cost"])
                    self.assertEqual(row["center"][1], 668)
                if number in (27, 32, 37, 43):
                    name, x = {
                        27: ("山", 160),
                        32: ("能天使", 407),
                        37: ("煌", 1220),
                        43: ("艾雅法拉", 1102),
                    }[number]
                    found = next(r for r in seen if r["name"] == name)
                    self.assertLessEqual(abs(found["center"][0] - x), 3)

    def test_insufficient_or_unknown_cost_and_dimmed_cards(self):
        frame = read_image(SOURCE, "026-view.png")
        for cost in (None, False, 0, 9, 100):
            self.assertFalse(any(card["available"] for card in cards(frame, cost)))
        lit = [card["name"] for card in cards(frame, 99) if card["available"]]
        self.assertEqual(lit, ["山"])

    def test_duplicated_portrait_and_missing_portrait_are_rejected(self):
        frame = read_image(SOURCE, "027-decision.png")
        frame[635:710, 440:520] = frame[635:710, 120:200]
        names = {r["name"] for r in cards(frame, 18)}
        self.assertNotIn("山", names)
        self.assertNotIn("能天使", names)
        self.assertIn("风笛", names)

    def test_title_and_both_pause_bars_required(self):
        frame = read_image(SOURCE, "026-view.png")
        for y0, y1, x0, x1 in ((51, 72, 602, 677), (35, 73, 1185, 1208), (35, 73, 1208, 1234)):
            sample = frame.copy()
            sample[y0:y1, x0:x1] = 0
            self.assertFalse(practice(sample))
        self.assertFalse(practice(frame[:600]))
        self.assertEqual(cards(frame[:600], 11), [])
        self.assertEqual(cards(np.zeros_like(frame), 11), [])
