"""用已确认的友方血条在已有的相机参数中选择本局投影。只用于串行演习。"""

from contextlib import contextmanager
from math import dist
from statistics import median
from unittest.mock import patch

import cv2
import numpy as np


def bar_midpoint(image, expected):
    """在原有 24 像素窗口内找完整且唯一的长条，残血、遮挡、重叠不作标定点。"""
    if image.shape != (720, 1280, 3) or image.dtype != np.uint8:
        return None
    x, y = expected
    if not (80 <= x < 1200 and 105 <= y < 558):
        return None
    region = image[y - 30 : y + 31, x - 80 : x + 81]
    mask = cv2.inRange(region, (205, 162, 80), (251, 216, 142))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((1, 17), np.uint8))
    points = []
    for left, top, width, height, count in cv2.connectedComponentsWithStats(mask)[2][1:].tolist():
        if not (78 <= width <= 88 and 3 <= height <= 6 and count >= width * height * 0.92):
            continue
        dx = left + (width - 1) / 2 - 80
        dy = top + (height - 1) / 2 - 30
        if abs(dx) <= 24 and abs(dy) <= 24:
            points.append((x + dx, y + dy))
    return points[0] if len(points) == 1 else None


class Calibration:
    """只接收在原判据下成功的回执。足够且一致时换一次相机，否则沿用关卡默认值。"""

    def __init__(self, maps, stage):
        self.stage = stage
        self.maps = maps
        self.start = maps.VIEWS[stage]
        self.cameras = tuple(dict.fromkeys(maps.VIEWS.values()))
        self.samples = {}
        self.selected = None

    def expected(self, tile, high):
        x, y = self.maps.center(self.stage, *tile, high=high)
        return x, y + 36

    def observe(self, image, tile, high):
        tile = tuple(tile)
        if self.selected is not None or tile in self.samples:
            return None
        measured = bar_midpoint(image, self.expected(tile, high))
        if measured is None:
            return None
        self.samples[tile] = (high, measured)
        if len(self.samples) < 3 or any(len({p[i] for p in self.samples}) < 2 for i in (0, 1)):
            return None
        # 仅在该局的串行进程内试投影，候选来自项目已有相机表，不拟合自由变换。
        scores = []
        for view in self.cameras:
            with patch.dict(self.maps.VIEWS, {self.stage: view}):
                errors = [
                    dist(self.expected(cell, elevated), point)
                    for cell, (elevated, point) in self.samples.items()
                ]
                scores.append((median(errors), max(errors), view))
        scores.sort()
        best, worst, view = scores[0]
        if len(scores) < 2 or view == self.start or worst > 7 or scores[1][0] - best < 5:
            return None
        self.selected = view
        return dict(
            original=self.start,
            chosen=view,
            points=[(tile, *v) for tile, v in self.samples.items()],
            errors=[(round(mid, 3), round(peak, 3), cam) for mid, peak, cam in scores],
        )


@contextmanager
def calibrate(trial, round2):
    """保持地图文件不变，下一次观察起使用选定相机，退出或异常自动恢复。"""
    maps = round2.maps
    solver = Calibration(maps, trial.stage)
    deploy = trial.deploy

    def with_feedback(action, *args, **kwargs):
        # Transfer.observe 返回的就是本次判定所用的帧。仅在这次部署中保留引用，
        # 避免另行截屏，或把上一次的成功回执拿来标定。
        feedback = None
        observe = trial.observe

        def record(name, *args, **kwargs):
            nonlocal feedback
            image = observe(name, *args, **kwargs)
            feedback = image if name == "feedback" else None
            return image

        with patch.object(trial, "observe", record):
            ok = deploy(action, *args, **kwargs)
        if ok and feedback is not None and solver.selected is None:
            change = solver.observe(feedback, action["tile"], action["operator"] in round2.HIGH)
            if change:
                trial.log("view_calibrated", image=trial.latest.name, **change)
                maps.VIEWS[trial.stage] = solver.selected
        return ok

    with patch.dict(maps.VIEWS), patch.object(trial, "deploy", with_feedback):
        yield
