"""卡栏白线与右下角选向框相接时，用可见边重建中心，只输出校验结果。"""

import cv2
import numpy as np

from ark.edge_face import _alignment


def _segments(mask):
    cols = np.flatnonzero(mask)
    if not len(cols):
        return []
    return np.split(cols, np.flatnonzero(np.diff(cols) > 1) + 1)


def _intersection(a, b, c, d, limits):
    """两段白边只能朝屏幕以外延长，不能倒推或近似平行求交。"""
    m = np.column_stack((b - a, c - d))
    if abs(np.linalg.det(m)) < 5000:
        return None
    k = np.linalg.solve(m, c - a)
    if not np.all((1 <= k) & (k <= limits)):
        return None
    return a + k[0] * (b - a)


def _reconstruct(mask, dest):
    # 右侧和底部各两个切点。上边与左边在同一连通域，右下短边必须独立。
    _, lab, stats, _ = cv2.connectedComponentsWithStats(mask)
    cuts = _segments(mask[:, -1])
    hi, lo = [np.array([1279.0, c.mean()]) for c in cuts]
    i, j = [lab[c[0], -1] for c in cuts]
    x, y, w, h, a = stats[i]
    if i == j or not (370 <= w <= 525 and 400 <= h <= 525 and y > 0 and 2300 <= a <= 7800):
        return None
    yy, xx = np.where(lab == i)
    top = np.array([np.median(xx[yy == y]), y])
    left = np.array([x, np.median(yy[xx == x])])
    btm = _segments(mask[-1])
    if [lab[-1, c[0]] for c in btm] != [i, j] or not 220 <= stats[j, 4] <= 1450:
        return None
    bl, br = [np.array([c.mean(), 719.0]) for c in btm]
    bottom = _intersection(left, bl, lo, br, (1.65, 2.85))
    if bottom is None or not 719 < bottom[1] <= 840:
        return None
    right = _intersection(top, hi, br, lo, (2.3, 4.65))
    if right is None or not 1279 < right[0] <= 1464:
        return None
    poly = np.rint([top, left, bottom, right]).astype(np.int32)
    dx, dy = np.ptp(poly, axis=0)
    if not (
        500 <= dx <= 655
        and 410 <= dy <= 595
        and 1.04 <= dx / dy <= 1.32
        and 103000 <= cv2.contourArea(poly) <= 190000
    ):
        return None
    tip, west, low, east = poly
    if not (
        cv2.isContourConvex(poly)
        and west[0] < tip[0] < low[0] < east[0]
        and tip[1] < east[1] < west[1] < low[1]
    ):
        return None
    start, end = np.array([top, top, left, br]), np.array([left, hi, bl, lo])
    if np.any(np.linalg.norm(end - start, axis=1) < 76):
        return None
    edges = np.rint(np.linspace(start, end, 120)).astype(int)
    near = cv2.dilate(((lab == i) | (lab == j)).astype(np.uint8), np.ones((5, 5), np.uint8))
    if near[edges[:, :, 1], edges[:, :, 0]].mean(0).min() < 0.95:
        return None
    return _alignment(poly, dest)


def bar_corner(im, dest):
    if (
        im.shape != (720, 1280, 3)
        or im.dtype != np.uint8
        or not 1000 <= dest[0] <= 1160
        or not 460 <= dest[1] <= 550
    ):
        raise ValueError("不在右下角")
    white = cv2.inRange(im, (235,) * 3, (255,) * 3)
    bottom = _segments(white[-1])
    side = _segments(white[:, -1])
    if (
        len(bottom) != 2
        or len(side) != 2
        or not all(2 <= len(part) <= 14 for part in bottom + side)
    ):
        raise ValueError("边界切点异常")
    a, b = bottom[0][-1] + 1, bottom[1][0]
    if not 80 <= b - a <= 245 or np.count_nonzero(white[716:719, a:b].all(axis=1)) < 2:
        raise ValueError("未发现跨越两斜边的水平卡栏")
    # 两侧端点、右侧端点和原有斜边保持不动，只切断连通两端的横线。
    for margin in (4, 10):
        mask = white.copy()
        mask[716:719, a + margin : b - margin] = 0
        result = _reconstruct(mask, dest)
        if not result:
            raise ValueError("分离后仍缺少独立的四段白线")
        if margin == 4:
            first = result["corners"]
        elif first != result["corners"]:
            raise ValueError("两种分离宽度的顶点不一致")
    result["reconstructed"] = "bar_corner"
    return result
