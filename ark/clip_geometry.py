"""Retrospective measurement of a clipped white outline. No input commands.

The image alone determines up to one polygon. Its estimated centre is only
compared with the commanded endpoint in the separate audit module.
"""

import itertools
import math

import cv2
import numpy as np


def _lines(mask):
    """Merge nearly collinear detections, then fit to nearby white pixels."""
    detected = cv2.HoughLinesP(mask, 1, np.pi / 360, 59, minLineLength=92, maxLineGap=10)
    if detected is None:
        return [], []
    segments = []
    for x, y, u, v in detected.reshape(-1, 4).astype(float):
        if abs(x - u) < 55:
            continue
        slope = (v - y) / (u - x)
        if 0.38 < abs(slope) < 1.82:
            segments.append((math.hypot(x - u, y - v), slope, y - slope * x, (u + x) / 2))
    if not 4 <= len(segments) <= 260:
        return [], []
    py, px = np.nonzero(mask)
    lines = []
    for _, m, b, mid in sorted(segments, reverse=True):
        if any(abs(s - m) < 0.07 and abs((s - m) * mid + t - b) < 10 for s, t in lines):
            continue
        for tol in (5.0, 3.4):
            keep = abs(m * px + b - py) < tol * math.hypot(1, m)
            if np.count_nonzero(keep) < 120:
                break
            vx, vy, cx, cy = (
                cv2.fitLine(
                    np.stack((px[keep], py[keep]), axis=1).astype(np.float32),
                    cv2.DIST_HUBER,
                    0,
                    0.01,
                    0.01,
                )
                .ravel()
                .tolist()
            )
            if abs(vx) < 0.4:
                break
            m = vy / vx
            b = cy - m * cx
        else:
            if 0.38 < abs(m) < 1.82:
                lines.append((m, b))
    return [p for p in lines if p[0] > 0], [p for p in lines if p[0] < 0]


def _cross(a, b):
    x = (b[1] - a[1]) / (a[0] - b[0])
    return x, a[0] * x + a[1]


def _validate(points, near, white):
    """A convex hollow outline needs four separately supported visible sides."""
    x, y = points.T
    order = (y.argmin(), x.argmin(), y.argmax(), x.argmax())
    if len(set(order)) != 4:
        return None
    p = points[list(order)]
    w, h = np.ptp(x), np.ptp(y)
    if not 360 <= w <= 610 or not 295 <= h <= 570 or not 1 <= w / h <= 1.46:
        return None
    if abs(p[0, 0] - p[2, 0]) > w * 0.31 or abs(p[1, 1] - p[3, 1]) > h * 0.3:
        return None
    if np.count_nonzero((x < 0) | (x > 1279) | (y < 0) | (y > 719)) > 1:
        return None
    if x.min() < -125 or x.max() > 1404 or y.min() < -155 or y.max() > 874:
        return None
    poly = p.astype(np.float32)
    if not cv2.isContourConvex(poly) or not 58_000 <= cv2.contourArea(poly) <= 165_000:
        return None
    supports = []
    for start, end in zip(p, np.roll(p, 1, axis=0), strict=True):
        points = np.rint(np.linspace(start, end, 180)).astype(int)
        x, y = points.T
        visible = (x >= 0) & (x < 1280) & (y >= 0) & (y < 720)
        if visible.sum() < 84:
            return None
        supports.append(float((near[y[visible], x[visible]] > 0).mean()))
    if min(supports) < 0.93:
        return None
    inner = np.zeros_like(white)
    cv2.fillConvexPoly(inner, np.rint(p * 0.80 + p.mean(axis=0) * 0.2).astype(np.int32), 255)
    if cv2.countNonZero(white & inner) > 0.08 * cv2.countNonZero(inner):
        return None
    return p, min(supports)


def estimate(im):
    if im.shape != (720, 1280, 3) or im.dtype != np.uint8:
        raise ValueError("只接受 1280 × 720 原图")
    mask = cv2.inRange(im, (232, 232, 232), (255, 255, 255))
    positive, negative = _lines(mask)
    if not (2 <= len(positive) <= 8 and 2 <= len(negative) <= 8):
        return None
    near = cv2.dilate(mask, np.ones((7, 7), np.uint8))
    proposals = []
    for p in itertools.combinations(positive, 2):
        for n in itertools.combinations(negative, 2):
            points = np.asarray([_cross(a, b) for a in p for b in n])
            candidate = _validate(points, near, mask)
            if candidate is not None:
                proposals.append(candidate)
    if not proposals:
        return None
    corners, support = max(proposals, key=lambda sample: sample[1])
    if any(np.linalg.norm(c - corners, axis=1).max() > 10 for c, _ in proposals):
        return None
    off = ((corners < 0) | (corners > [1279, 719])).any()
    return {
        "corners": corners.round(2).tolist(),
        "center": corners.mean(axis=0).round(2).tolist(),
        "support": round(support, 4),
        "clipped": bool(off),
    }
