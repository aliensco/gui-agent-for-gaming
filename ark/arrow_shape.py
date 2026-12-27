"""Check selected directions from the four screen corners and pixels only.

The thin selector diamond and thick chevron are separate objects. The former
sets the two slopes at each candidate apex. Require both thick arms and a
darker region outside them. This is an offline measurement, never a controller.
"""

from functools import lru_cache

import cv2
import numpy as np

DIRECTIONS = ("up", "left", "down", "right")
NORMALS = np.array([(0, -1), (-1, 0), (0, 1), (1, 0)])
RADIUS = 57


@lru_cache(maxsize=128)
def templates(ends, shift):
    """Two core strokes and the union of their outer, parallel negatives."""
    centre = np.array([RADIUS, RADIUS])
    masks = np.zeros((3, 2 * RADIUS + 1, 2 * RADIUS + 1), np.float32)
    for i, delta in enumerate(ends):
        endpoint = centre + delta
        cv2.line(masks[i], centre, endpoint, 1, 3)
        cv2.line(masks[2], centre + shift, endpoint + shift, 1, 3)
    return tuple(m / m.sum() for m in masks)


def _score(image, point, adjacent, normal):
    tangential = normal[::-1]
    near = point + 7 * normal - 13 * tangential
    far = point + 34 * normal + 13 * tangential
    low, high = np.minimum(near, far), np.maximum(near, far)
    # Pad missing pixels with zeros. Out-of-image corners provide no evidence.
    height, width = image.shape[:2]
    if (high < 0).any() or (low >= (width, height)).any():
        return None
    left, top = low - RADIUS
    right, bottom = high + RADIUS + 1
    roi = image[max(0, top) : bottom, max(0, left) : right]
    mask = cv2.inRange(roi, (215, 215, 215), (255, 255, 255))
    if cv2.countNonZero(mask) < 275:
        return None
    mask = (
        cv2.copyMakeBorder(
            mask,
            max(0, -top),
            max(0, bottom - height),
            max(0, -left),
            max(0, right - width),
            cv2.BORDER_CONSTANT,
            value=0,
        ).astype(np.float32)
        / 255
    )
    vectors = adjacent - point
    ends = np.rint(43 * vectors / np.linalg.norm(vectors, axis=1)[:, None]).astype(int)
    probes = templates(tuple(map(tuple, ends)), tuple(normal * 12))
    first, second, surrounding = [cv2.matchTemplate(mask, p, cv2.TM_CCORR) for p in probes]
    support = np.minimum(first, second)
    scores = np.where((support >= 0.75) & (surrounding < 0.28), support - surrounding, 0)
    _, score, _, where = cv2.minMaxLoc(scores)
    if score < 0.65:
        return None
    apex = low + where
    points = np.vstack((apex, apex + ends))
    return [*points.min(axis=0).tolist(), *(np.ptp(points, axis=0) + 1).tolist()]


def detect(image, corners):
    if image.shape != (720, 1280, 3) or image.dtype != np.uint8:
        raise ValueError("Expected 720p BGR image")
    p = np.asarray(corners, dtype=float)
    if p.shape != (4, 2) or not np.isfinite(p).all() or (abs(p) > 2000).any():
        return None
    p = np.rint(p).astype(int)
    x, y = p.T
    order = (y.argmin(), x.argmin(), y.argmax(), x.argmax())
    if len(set(order)) != 4:
        return None
    p = p[list(order)]
    if not cv2.isContourConvex(p.astype(np.int32)):
        return None
    candidates = []
    for i, normal in enumerate(NORMALS):
        box = _score(image, p[i], p[[i - 1, (i + 1) % 4]], normal)
        if box is not None:
            candidates.append(dict(direction=DIRECTIONS[i], box=box))
    return candidates[0] if len(candidates) == 1 else None
