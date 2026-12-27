"""1280×720 单队首轮部署的图像读数。仅使用本地 PNG 作为参考。"""

from functools import cache
from pathlib import Path

import cv2
import numpy as np

from ark import real_digits
from vision.images import read_image, similarity

SOURCE = Path(__file__).resolve().parents[1] / "runs" / "ark-17-pilot"
# 手工读出的首轮卡片费用，以及该卡在亮起的参考帧中的横坐标。
CARDS = {
    "山": (10, "027-decision.png", 160),
    "风笛": (12, "027-decision.png", 373),
    "能天使": (13, "027-decision.png", 480),
    "夜莺": (18, "027-decision.png", 587),
    "棘刺": (19, "038-pre-drop.png", 630),
    "艾雅法拉": (20, "038-pre-drop.png", 985),
    "塞雷娅": (22, "038-pre-drop.png", 1102),
    "煌": (23, "038-pre-drop.png", 1220),
}


@cache
def _reference(name):
    return read_image(SOURCE, name)


@cache
def _bank():
    return real_digits.train(SOURCE)[0]


def read_hud(im):
    return real_digits.predict(im, _bank())[0]


def practice(im):
    """只认演习中标题及右上角白色暂停双竖线同时存在的普通画面。"""
    if im.shape != (720, 1280, 3) or im.dtype != np.uint8:
        return False
    ref = _reference("027-decision.png")
    title = im[51:72, 602:677]
    if similarity(title, ref[51:72, 602:677]) < 0.90:
        return False
    for left, right in ((1185, 1208), (1208, 1234)):
        expected = ref[35:73, left:right].min(axis=2) > 219
        observed = im[35:73, left:right].min(axis=2) > 219
        if np.count_nonzero(expected & observed) < 0.85 * np.count_nonzero(expected | observed):
            return False
    return True


def cards(im, cost):
    """卡栏全域按头像重新搜索。重复头像或名称冲突拒绝，灰卡只报告位置。"""
    if im.shape != (720, 1280, 3) or im.dtype != np.uint8:
        return []
    bar = im[624:717]
    found = []
    for name, (price, file, x) in CARDS.items():
        icon = _reference(file)[638:708, x - 32 : x + 32]
        scores = cv2.matchTemplate(bar, icon, cv2.TM_CCOEFF_NORMED)
        _, peak, _, (u, v) = cv2.minMaxLoc(scores)
        if peak < 0.80:
            continue
        scores[:, max(0, u - 45) : u + 46] = -1
        if scores.max() >= 0.78 and peak - scores.max() < 0.09:
            continue
        patch = bar[v : v + 70, u : u + 64]
        lit = float(patch.mean()) >= 0.70 * float(icon.mean())
        affordable = type(cost) is int and price <= cost <= 99
        found.append(
            dict(name=name, cost=price, center=[u + 32, 668], available=lit and affordable)
        )
    return sorted(
        (
            c
            for c in found
            if all(c is other or abs(c["center"][0] - other["center"][0]) > 60 for other in found)
        ),
        key=lambda c: c["center"][0],
    )
