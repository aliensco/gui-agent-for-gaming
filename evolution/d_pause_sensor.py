"""在同一局的普通战斗截图上验证暂停标志，排除双竖线、黑屏和切换到别的页面。"""

import cv2
import numpy as np


def play_icon(im):
    """右上角必须由双竖线变成一个朝右的白色三角。"""
    if im.shape != (720, 1280, 3) or im.dtype != np.uint8:
        return False
    region = im[26:80, 1179:1240]
    white = cv2.inRange(region, (207, 207, 207), (255, 255, 255))
    parts = cv2.findContours(white, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
    parts = [c for c in parts if cv2.contourArea(c) > 46]
    if len(parts) != 1:
        return False
    shape = parts[0]
    x, y, w, h = cv2.boundingRect(shape)
    if not (
        17 <= w <= 47 and 16 <= h <= 43 and abs(x + w / 2 - 30) < 10 and abs(y + h / 2 - 27) < 7
    ):
        return False
    points = cv2.approxPolyDP(shape, 0.065 * cv2.arcLength(shape, True), True).reshape(-1, 2)
    if len(points) != 3:
        return False
    base1, base2, top = sorted(points, key=lambda p: p[0])
    return bool(
        top[0] - base2[0] >= w * 0.38
        and abs(base2[1] - base1[1]) > h * 0.65
        and abs(top[1] - (y + h / 2)) < h * 0.36
    )


class PauseSensor:
    def __init__(self, original):
        self.title = original[51:72, 602:677].copy()

    def paused(self, im):
        if not play_icon(im):
            return False
        score = cv2.matchTemplate(im[48:75, 598:681], self.title, cv2.TM_CCOEFF_NORMED)
        return float(score.max()) > 0.8
