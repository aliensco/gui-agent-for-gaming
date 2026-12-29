"""真实投影 + 合成色条，不依赖设备、用户截图和模型。"""

import unittest
from math import dist
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from ark import round2_maps as maps
from evolution.d_camera import Calibration, bar_midpoint, calibrate

POINTS = [((4, 3), False), ((5, 5), True), ((3, 4), True)]


def frame(stage, tile, high, view, offset=(0, 0)):
    im = np.zeros((720, 1280, 3), np.uint8)
    with patch.dict(maps.VIEWS, {stage: view}):
        x, y = maps.center(stage, *tile, high=high)
    x += offset[0]
    y += 36 + offset[1]
    im[y - 2 : y + 3, x - 41 : x + 42] = (228, 190, 110)
    return im


class Vision(unittest.TestCase):
    def test_default_and_sparse(self):
        for stage in ("2-2", "2-4", "2-5", "2-6", "3-1"):
            default = maps.VIEWS[stage]
            s = Calibration(maps, stage)
            for tile, high in POINTS:
                self.assertIsNone(s.observe(frame(stage, tile, high, default), tile, high))
            self.assertIsNone(s.selected)
            self.assertEqual(maps.VIEWS[stage], default)
        solver = Calibration(maps, "2-5")
        for tile, high in POINTS[:2] * 4:
            self.assertIsNone(
                solver.observe(frame("2-5", tile, high, maps.VIEWS["2-6"]), tile, high)
            )
        self.assertIsNone(solver.selected)

    def test_reject_multiple_short_and_outside(self):
        im = frame("2-5", (4, 3), False, maps.VIEWS["2-5"])
        x, y = maps.center("2-5", 4, 3)
        at = (x, y + 36)
        self.assertEqual(bar_midpoint(im, at), at)
        self.assertIsNone(bar_midpoint(im[:400], at))
        self.assertIsNone(bar_midpoint(im, (x - 25, y + 36)))
        im[y + 53 : y + 58, x - 41 : x + 42] = (228, 190, 110)
        self.assertIsNone(bar_midpoint(im, at))
        im[:, x + 10 :] = 0
        self.assertIsNone(bar_midpoint(im, at))

    def test_refuse_inconsistent_evidence(self):
        c = Calibration(maps, "2-5")
        for i, (tile, high) in enumerate(POINTS):
            cam = maps.VIEWS["2-6" if i < 2 else "2-5"]
            self.assertIsNone(c.observe(frame("2-5", tile, high, cam), tile, high))
        self.assertIsNone(c.selected)

    def test_confirmed_only_and_restore_on_exception(self):
        default = maps.VIEWS["2-5"]
        wide = maps.VIEWS["2-6"]
        match = SimpleNamespace(
            stage="2-5",
            observe=Mock(),
            deploy=Mock(),
            log=Mock(),
            latest=Path("f.png"),
        )
        results = iter([False, True, True, True, True])

        def deploy(action):
            match.observe("pre-drop")
            match.observe("feedback")
            return next(results)

        match.deploy.side_effect = deploy
        old, old_observe = match.deploy, match.observe
        with self.assertRaisesRegex(RuntimeError, "end"):
            with calibrate(match, SimpleNamespace(maps=maps, HIGH={"h"})):
                for i, (tile, high) in enumerate([((7, 2), False), *POINTS, ((6, 5), True)]):
                    old_observe.return_value = frame("2-5", tile, high, wide)
                    match.deploy({"operator": "h" if high else "l", "tile": tile})
                    self.assertEqual(maps.VIEWS["2-5"], wide if i >= 3 else default)
                match.log.assert_called_once()
                raise RuntimeError("end")
        self.assertEqual(maps.VIEWS["2-5"], default)
        self.assertIs(match.deploy, old)
        self.assertIs(match.observe, old_observe)

    def test_no_feedback_does_not_reuse_previous_image(self):
        match = SimpleNamespace(stage="2-5", observe=Mock(), log=Mock(), latest=Path("f.png"))
        match.deploy = Mock(return_value=True)
        with (
            patch.object(Calibration, "observe") as observe,
            calibrate(match, SimpleNamespace(maps=maps, HIGH=set())),
        ):
            match.deploy({"operator": "l", "tile": [4, 3]})
        observe.assert_not_called()

    def test_measured_three_points_and_unseen_selector(self):
        # 2-5 实测中心，合成完整色条。选向框未参与拟合。
        measured = [(593.5, 317), (691.5, 471.5), (491, 382)]
        solver = Calibration(maps, "2-5")
        for (tile, high), (x, y) in zip(POINTS, measured, strict=True):
            im = np.zeros((720, 1280, 3), np.uint8)
            im[int(y) - 2 : int(y + 3.5), int(x) - 41 : int(x + 42.5)] = (228, 190, 110)
            change = solver.observe(im, tile, high)
        self.assertEqual([v[2] for v in change["points"]], measured)
        self.assertEqual(change["errors"][1][:2], (12.104, 18.111))
        self.assertEqual(change["errors"][0][:2], (2.0, 3.041))
        self.assertEqual(solver.selected, maps.VIEWS["2-6"])
        center = (511.75, 232)
        for view, expected in [(solver.start, 22.651), (solver.selected, 7.215)]:
            with patch.dict(maps.VIEWS, {"2-5": view}):
                target = maps.center("2-5", 2, 2, side=True, high=True)
            self.assertAlmostEqual(dist(center, target), expected, places=3)
