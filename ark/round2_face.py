"""第二轮 720P 完整选向框复核。只读图像，缺框、截边或多框均拒绝。"""

import math

import cv2
import numpy as np


def _diamonds(im):
    # 保持原始连通关系，避免闭运算把卡牌外框接入选向白线。
    white = cv2.inRange(im, (235, 235, 235), (255, 255, 255))
    near = cv2.dilate(white, np.ones((5, 5), np.uint8))
    contours, _ = cv2.findContours(white, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        area = cv2.contourArea(contour)
        # 近端大框和远端小框实测约 146258 和 64028 平方像素。
        if not 60_000 <= area <= 155_000:
            continue
        polygon = cv2.approxPolyDP(contour, 0.02 * cv2.arcLength(contour, True), True)
        if len(polygon) != 4 or not cv2.isContourConvex(polygon):
            continue
        if abs(cv2.contourArea(polygon) - area) > area * 0.035:
            continue
        p = polygon.reshape(4, 2)
        left, right = p[p[:, 0].argmin()], p[p[:, 0].argmax()]
        top, bottom = p[p[:, 1].argmin()], p[p[:, 1].argmax()]
        width, height = right[0] - left[0], bottom[1] - top[1]
        if not (0 < left[0] < right[0] < 1279 and 0 < top[1] < bottom[1] < 719):
            continue
        if not (360 <= width <= 610 and 295 <= height <= 540 and 1.02 <= width / height <= 1.4):
            continue
        if abs(top[0] - bottom[0]) > width * 0.28 or abs(left[1] - right[1]) > height * 0.25:
            continue
        other = np.roll(p, 1, axis=0)
        if np.abs(p - other).min() < 100:
            continue
        # 必须四条边各自有连续白线。实心白块没有中空选向框所需的内部空间。
        points = np.rint(np.linspace(p, other, 160)).astype(int)
        if (near[points[:, :, 1], points[:, :, 0]] > 0).mean(axis=0).min() < 0.96:
            continue
        inner = np.zeros_like(white)
        cv2.fillConvexPoly(inner, np.rint(p * 0.82 + p.mean(axis=0) * 0.18).astype(np.int32), 255)
        if cv2.countNonZero(cv2.bitwise_and(white, inner)) > 0.08 * cv2.countNonZero(inner):
            continue
        yield p


def safe_face(im, dest):
    """先独立定位唯一完整白框，再比较请求落点。调用者必须检查 aligned。"""
    if not isinstance(im, np.ndarray) or im.shape != (720, 1280, 3) or im.dtype != np.uint8:
        raise ValueError("需要 1280×720 BGR 原图")
    candidates = list(_diamonds(im))
    if len(candidates) != 1:
        raise ValueError("没有唯一完整的选向菱形")
    corners = candidates[0]
    mid = corners.mean(axis=0)
    requested = np.asarray(dest, dtype=float)
    if requested.shape != (2,) or not (0 <= requested[0] < 1280 and 0 <= requested[1] < 720):
        raise ValueError("目标落点越界")
    offset = math.dist(mid, requested)
    return dict(
        corners=corners.tolist(),
        midpoint=mid.tolist(),
        requested=list(dest),
        offset_px=round(offset, 3),
        limit_px=32,
        aligned=offset <= 32,
    )
