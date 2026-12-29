"""可选的右侧和下沿选向框恢复。只读取已有图像和状态，不发出操作。"""

from contextlib import contextmanager
from unittest.mock import patch

import cv2
import numpy as np

from ark import edge_face
from ark.edge_face import _alignment, _clipped
from ark.edge_face import edge_face as _standard


def _right(im, dest):
    for threshold in (235, 210):
        mask = cv2.inRange(im, (threshold,) * 3, (255,) * 3)
        if threshold == 210:
            mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
        options = []
        for i, (x, y, w, h, a) in enumerate(stats[1:], 1):
            if not (
                x + w == 1280
                and y > 0
                and y + h < 720
                and 320 <= w <= 560
                and 255 <= h <= 525
                and 1250 <= a <= 12500
            ):
                continue
            corners = _clipped(np.rot90(labels == i), True)
            if corners is None:
                continue
            # 逆转九十度，恢复为上、左、下、右，保留裁出画面的角点。
            corners = np.column_stack((1279 - corners[:, 1], corners[:, 0]))[[1, 2, 3, 0]]
            options.append(corners)
        if len(options) > 1:
            raise ValueError("右边界有多个选向框")
        if options:
            result = _alignment(options[0], dest)
            result["reconstructed"] = "right"
            return result
    return None


def _near_bottom(im, dest):
    mask = cv2.inRange(im, (235,) * 3, (255,) * 3)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    options = []
    for i, (x, y, w, h, a) in enumerate(stats[1:], 1):
        if not (
            x > 0
            and x + w < 1280
            and y + h == 720
            and y > 0
            and 545 <= w <= 620
            and 390 <= h <= 525
            and 2500 <= a <= 9500
        ):
            continue
        corners = _clipped(labels == i, False, max_area=175000)
        if corners is None:
            continue
        # 隐藏顶点必须在底部，四条可见边均需有白线，另外核对两条对角线比例。
        span = np.ptp(corners, axis=0)
        if 0.96 <= span[0] / span[1] <= 1.23 and 720 < corners[2, 1] <= 840:
            options.append(corners)
    if len(options) != 1:
        raise ValueError("近景底边未找到唯一的选向框")
    g = _alignment(options[0], dest)
    g["reconstructed"] = "near_bottom"
    return g


def extended_face(im, dest):
    """原识别器无结果后调用，缺少明确几何证据时中止。"""
    try:
        return _standard(im, dest)
    except ValueError:
        if im.shape != (720, 1280, 3) or im.dtype != np.uint8:
            raise
    if dest[0] >= 970:
        right = _right(im, dest)
        if right is not None:
            return right
    if 470 <= dest[1] <= 564:
        return _near_bottom(im, dest)
    raise ValueError("目标与可恢复的屏幕边缘不符")


@contextmanager
def extended_selectors():
    """仅当前串行演习允许恢复边缘框，Transfer 原有的偏格拦截和禁止补滑保持不变。"""
    if edge_face.edge_face is not _standard:
        raise ValueError("不可叠加多个选向框识别器")
    with patch.object(edge_face, "edge_face", extended_face):
        yield
