"""仅处理选向外框被 720P 画面上沿或下沿截断的情况。"""

import math

import cv2
import numpy as np


def _clipped(mask, top, *, max_area=145000):
    border = 0 if top else 719
    ends = np.flatnonzero(mask[border])
    runs = np.split(ends, np.flatnonzero(np.diff(ends) > 1) + 1)
    if len(runs) != 2 or any(len(r) > 22 for r in runs):
        return None
    y, x = np.nonzero(mask)
    left = np.array([x.min(), np.median(y[x == x.min()])])
    right = np.array([x.max(), np.median(y[x == x.max()])])
    far = y.max() if top else y.min()
    apex = np.array([np.median(x[y == far]), far])
    cuts = [np.array([r.mean(), border]) for r in runs]
    if not left[0] < cuts[0][0] < cuts[1][0] < right[0]:
        return None
    # 只延长同一连通域内两条可见斜边，不假设镜头投影完全对称。
    mat = np.column_stack((cuts[0] - left, right - cuts[1]))
    if abs(np.linalg.det(mat)) < 4000:
        return None
    ratios = np.linalg.solve(mat, right - left)
    if not all(1 <= t <= 2.6 for t in ratios):
        return None
    hidden = left + ratios[0] * (cuts[0] - left)
    if not (0 < abs(hidden[1] - border) <= 155 and left[0] < hidden[0] < right[0]):
        return None
    vertices = np.array([hidden, left, apex, right] if top else [apex, left, hidden, right])
    polygon = np.rint(vertices).astype(np.int32)
    if not cv2.isContourConvex(polygon) or not 65000 <= cv2.contourArea(polygon) <= max_area:
        return None
    edges = np.rint(np.linspace([left, right, left, right], [*cuts, apex, apex], 80)).astype(int)
    near = cv2.dilate(mask.astype(np.uint8), np.ones((9, 9), np.uint8))
    if near[edges[:, :, 1], edges[:, :, 0]].mean(axis=0).min() < 0.86:
        return None
    return polygon


def edge_face(im, dest):
    """只在完整外框查找失败后调用。偏格返回 aligned=False，证据不足抛出异常。"""
    if im.shape != (720, 1280, 3) or im.dtype != np.uint8:
        raise ValueError("非 720P 原图")
    # 高亮卡片边框可能紧邻白线，先按原始白线提取，避免闭运算把二者粘连。
    for threshold, close in [(235, False), (210, True)]:
        mask = cv2.inRange(im, (threshold,) * 3, (255, 255, 255))
        if close:
            mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        candidates = _find(mask)
        if candidates:
            break
    if len(candidates) != 1:
        raise ValueError("无法可靠还原唯一的边缘选向框")
    return _alignment(candidates[0], dest)


def _find(mask):
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    candidates = []
    for i, (x, y, w, h, area) in enumerate(stats[1:], 1):
        if not (360 <= w <= 580 and 255 <= h <= 525 and 1250 <= area <= 12500):
            continue
        if x == 0 or x + w == 1280 or (y == 0) == (y + h == 720):
            continue
        corners = _clipped(labels == i, y == 0)
        if corners is not None:
            candidates.append(corners)
    return candidates


def _alignment(corners, dest):
    midpoint = corners.mean(axis=0)
    offset = math.dist(midpoint, dest)
    return dict(
        corners=corners.tolist(),
        midpoint=midpoint.tolist(),
        requested=list(dest),
        offset_px=round(offset, 3),
        limit_px=32,
        aligned=offset <= 32,
    )
