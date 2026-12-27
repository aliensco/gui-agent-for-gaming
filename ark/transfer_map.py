"""四关 1280×720 图像几何与颜色检测。没有设备或网络依赖。"""

import math

import cv2
import numpy as np

# 来源为 MaaAssistantArknights/MaaResource 的静态地图
# resource/Arknights-Tile-Pos/main_XX-YY-obt-main-level_main_XX-YY.json。
# 列从左到右，行从上到下，全部门为地面。各项依次为宽度、终点（蓝门）、起点（红门）。
# 四关均为七行，使用相同的两套视角。
MAPS = {
    "1-6": (10, ((4, 3),), ((0, 1), (0, 5))),
    "1-7": (11, ((0, 3),), ((10, 1), (10, 3), (10, 5))),
    "1-8": (11, ((0, 1), (0, 5)), ((10, 2), (10, 4), (9, 6))),
    "2-1": (11, ((10, 3),), ((0, 1), (3, 3))),
}
VIEWS = ((0.0, -4.81, -7.76), (0.5975098586953793, -5.31, -8.642108163374733))

# 只选静态地图中可部署的道路和高台，顺序不表示部署优先级。
# buildableType 和 heightType 分别为地面 (1,0) 与高台 (2,1)。
EXTRA_SITES = {
    "1-7": (
        [(2, 3, "up"), (1, 3, "right")],
        [(1, 2, "right"), (1, 4, "right")],
        "蓝门(0,3)，右侧三个红门，(3,3)不可部署。上下道路在(2,3)汇合。",
    ),
    "2-1": (
        [(4, 1, "left"), (5, 1, "left")],
        [(4, 2, "left"), (5, 2, "left")],
        "蓝门(10,3)，红门(0,1)和(3,3)。上方单行道路连接左右两侧，南邻是高台。",
    ),
}


def _map(stage):
    if stage not in MAPS:
        raise ValueError("关卡没有登记静态地图")
    return MAPS[stage]


def _image(im):
    if not isinstance(im, np.ndarray) or im.shape != (720, 1280, 3) or im.dtype != np.uint8:
        raise ValueError("需要 uint8 的 1280×720 BGR 原图")


def center(stage, x, y, side=False, high=False):
    """同 ark.pilot.center 的投影，水平原点取所在关卡的列中心。"""
    width = _map(stage)[0]
    if not (0 <= x < width and 0 <= y < 7):
        raise ValueError("地图坐标越界")
    cx, cy, cz = VIEWS[bool(side)]
    X, Y, Z = x - (width - 1) / 2 - cx, 3 - y - cy, -0.4 * int(high) - cz
    a = math.radians(10 if side else 0)
    u, z = X * math.cos(a) + Z * math.sin(a), Z * math.cos(a) - X * math.sin(a)
    d = (Y + math.sqrt(3) * z) / 2
    f = 360 / math.tan(math.radians(20))
    return round(640 + f * u / d), round(360 - f * (math.sqrt(3) * Y - z) / (2 * d))


def anchors(stage, im):
    """同一视角下至少一对红蓝门。计数按 MAPS 中的门顺序返回。"""
    _image(im)
    _, exits, starts = _map(stage)

    def count(tile, red, side):
        x, y = center(stage, *tile, side=side)
        # 门顶高于地面中心。裁除底部卡栏、顶部状态栏，右下起点可能只剩门顶。
        roi = im[max(75, y - 109) : min(587, y + 57), max(0, x - 83) : min(1280, x + 84)]
        if not roi.size:
            return 0
        b, g, r = cv2.split(roi.astype(np.int16))
        if red:
            mask = (r > 100) & (r > g + 45) & (r > b + 40)
        else:
            mask = (b > 105) & (b > r + 55) & (g > r + 18)
        return int(mask.sum())

    def inspect(side):
        blue = [count(tile, False, side) for tile in exits]
        red = [count(tile, True, side) for tile in starts]
        return dict(map_ok=max(blue) > 140 and max(red) > 140, blue=blue, red=red, side=side)

    normal = inspect(False)
    if normal["map_ok"]:
        return normal
    tilted = inspect(True)
    return tilted if tilted["map_ok"] else normal


def locate(stage, im, tile, high):
    """检测普通视角下目标附近的生命条。新增须由调用者对照前后两帧。"""
    _image(im)
    if isinstance(tile, str):
        tile = tuple(map(int, tile.split(",")))
    x, y = center(stage, *tile, high=high)
    # 1-7 实机测量的条中心相对格心的垂直偏移，允许少量残差。
    y += 36
    x0, y0 = max(0, x - 80), max(75, y - 30)
    roi = im[y0 : min(y + 31, 588), x0 : min(x + 81, 1280)]
    if not roi.size:
        return False
    mask = cv2.inRange(roi, (205, 162, 80), (251, 216, 142))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((1, 17), np.uint8))
    stats = cv2.connectedComponentsWithStats(mask, connectivity=8)[2]
    for left, top, w, h, area in stats[1:].tolist():
        if (
            25 <= w <= 100
            and 2 <= h <= 8
            and area >= 0.8 * w * h
            and abs(x0 + left + (w - 1) / 2 - x) <= 24
            and abs(y0 + top + (h - 1) / 2 - y) <= 24
        ):
            return True
    return False
