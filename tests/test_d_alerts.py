"""离线构造已知目标、干扰和同帧决策，测试不需要账号或周边游戏文件。"""

import unittest
from unittest.mock import patch

import cv2
import numpy as np

from ark import formal, transfer
from evolution.d_alerts import Monitor, _kernels, _to_door, warn_on_threats


def image():
    return np.zeros((720, 1280, 3), np.uint8)


def target(weight):
    # 整数倍采样的构造图只用于检查管线，实际效果另见审计表。
    mono = cv2.normalize(weight, None, 60, 200, cv2.NORM_MINMAX, dtype=cv2.CV_8U)
    return cv2.cvtColor(
        cv2.resize(mono, None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST), cv2.COLOR_GRAY2BGR
    )


def drone():
    im = image()
    roi = target(_kernels()[0][0])
    h, w = roi.shape[:2]
    roi[h // 2 : h // 2 + 5, w // 2 : w // 2 + 5] = (18, 16, 208)
    im[120 : 120 + h, 240 : 240 + w] = roi
    return im


class Alerts(unittest.TestCase):
    def test_bank_and_blank(self):
        air, land = _kernels()
        self.assertEqual((len(air), len(land)), (6, 13))
        for k in [*air, *(w for _, w, _, _ in land)]:
            self.assertAlmostEqual(float(k.mean()), 0, places=6)
            self.assertAlmostEqual(float(np.linalg.norm(k)), 1, places=5)
        m = Monitor()
        self.assertEqual(m.observe("2-6", image()), dict(air=[], ground=[], new_air=False))
        for frame in (image()[:360], image().astype(np.float32)):
            with self.assertRaises(ValueError):
                m.observe("2-6", frame)

    def test_air_color_and_wave(self):
        m = Monitor()
        im = drone()
        self.assertTrue(m.observe("3-1", im)["new_air"])
        again = m.observe("3-1", im)
        self.assertTrue(again["air"])
        self.assertFalse(again["new_air"])
        gray = cv2.cvtColor(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
        self.assertFalse(m.observe("3-1", gray)["air"])
        with patch("evolution.d_alerts._kernels", return_value=([], [])):
            for _ in range(14):
                m.observe("3-1", image())
        self.assertTrue(m.observe("3-1", im)["new_air"])

    def test_separate_doors_and_ally(self):
        im = image()
        _, kernel, dx, dy = _kernels()[1][3]
        roi = target(kernel)
        h, w = roi.shape[:2]
        for x, y in [(808, 170), (854, 550)]:
            im[y - dy : y - dy + h, x - dx : x - dx + w] = roi
        m = Monitor()
        self.assertFalse(m.observe("2-6", im)["ground"])
        for x, y in [(808, 170), (854, 550)]:
            im[y - dy + 10 : y - dy + 19, x - dx + 18 : x - dx + 28] = (5, 100, 210)
        allies = [dict(tile=[9, 2], visible=True), dict(tile=[9, 5], visible=False)]
        hits = {h["door"]: h for h in m.observe("2-6", im, allies)["ground"]}
        self.assertEqual(set(hits), {(10, 2), (10, 5)})
        self.assertFalse(hits[10, 2]["open"])
        self.assertEqual(hits[10, 2]["pending_block"], [(9, 2)])
        self.assertTrue(hits[10, 5]["open"])
        self.assertEqual(hits[10, 5]["steps"], 4)

    def test_detour_and_limit(self):
        doors = [(0, 1), (5, 0)]
        road = {(i, 0) for i in range(6)}
        self.assertIsNone(_to_door(road, doors, (0, 0)))
        self.assertEqual(_to_door(road, doors, (1, 0))[-1], (5, 0))
        self.assertIsNone(_to_door(road - {(2, 0)}, doors, (1, 0)))

    def test_optional_hook_restores_both_callers(self):
        snap = ({}, {}, {"description": "测试", "legal": {"克洛丝": [[0, 0]]}})
        with (
            patch.object(formal, "scene", return_value=snap) as a,
            patch.object(transfer, "scene", return_value=snap) as b,
        ):
            with warn_on_threats() as monitor:
                self.assertIsNone(monitor.enrich(None, "3-1", drone(), []))
                self.assertIs(formal.scene("3-1", image(), [], "id"), snap)
                for fn in (formal.scene, transfer.scene):
                    after = fn("3-1", drone(), [], "id")
                    self.assertIn("无人机", after[2]["description"])
                    self.assertEqual(after[2]["legal"], snap[2]["legal"])
                self.assertEqual(snap[2]["description"], "测试")
            self.assertIs(formal.scene, a)
            self.assertIs(transfer.scene, b)
