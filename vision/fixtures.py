"""确定性离线样本生成器。只生成几何图案；不读取真实帧，不向识别器注入标签。"""

import json
from pathlib import Path

import cv2
import numpy as np

from .images import save_image

SIZE = [960, 540]
GRID = [8, 4]
TILES = {
    "ground": [[2, 2], [3, 2], [4, 2], [5, 1], [1, 1]],
    "high": [[2, 1], [4, 1], [5, 2], [6, 1], [1, 2]],
}
ROI = {
    "cost": [374, 18, 66, 43],
    "life": [550, 18, 66, 43],
    "kills": [727, 18, 86, 43],
    "bar": [48, 415, 864, 116],
}
VIEWS = {"battle": (0, 0), "drag": (-25, 8), "direction": (28, -6)}
ANCHOR = [52, 18, 155, 43]
COLORS = {
    "battle": (119, 110, 14),
    "drag": (52, 132, 204),
    "direction": (189, 77, 116),
    "win": (56, 148, 29),
    "loss": (58, 47, 188),
}
OPS = ["岩", "星", "岚"]
INK = (245, 247, 248)


def _point(view, layer, u, v):
    """渲染用的透视相机，与识别端的单应估计分开。"""
    dx, dy = VIEWS[view]
    z = 1 - v * 0.033
    return np.array(
        [480 + dx + (u - 4) * 89 / z, 108 + dy + (v * 60 - (14 if layer == "high" else 0)) / z]
    )


def _box(img, rect, color):
    x, y, w, h = rect
    img[y : y + h, x : x + w] = color


def _text(img, s, at, color=INK, scale=0.52, weight=1):
    cv2.putText(img, s, at, cv2.FONT_HERSHEY_SIMPLEX, scale, color, weight, cv2.LINE_AA)


def _number(img, roi, value, shift=0, scale=1.0):
    x, y, w, h = roi
    _box(img, roi, (34, 26, 18))
    if value is None:
        return
    size = cv2.getTextSize(str(value), cv2.FONT_HERSHEY_SIMPLEX, scale, 2)[0]
    _text(img, str(value), (x + (w - size[0]) // 2 + shift, y + (h + size[1]) // 2), INK, scale, 2)


def _card(img, i, x, ready):
    _box(img, [x, 426, 114, 92], (71, 59, 39))
    _box(img, [x, 510, 114, 8], (114, 218, 84) if ready else (76, 73, 69))
    icon = img[433:481, x + 6 : x + 54]
    icon[:] = [(110, 82, 38), (86, 67, 162), (95, 126, 28)][i]
    if i == 0:
        cv2.fillConvexPoly(icon, np.int32([[6, 35], [22, 5], [43, 35]]), INK, cv2.LINE_AA)
    elif i == 1:
        cv2.circle(icon, (24, 24), 16, INK, 5, cv2.LINE_AA)
        cv2.circle(icon, (24, 24), 4, INK, -1)
    else:
        cv2.line(icon, (7, 8), (40, 39), INK, 5, cv2.LINE_AA)
        cv2.line(icon, (8, 39), (40, 8), INK, 5, cv2.LINE_AA)
    _text(img, ["ROCK", "STAR", "WIND"][i], (x + 8, 501))
    _number(img, [x + 56, 435, 54, 42], [9, 12, 15][i])


def _render(kind, serial, cost=25, life=3, kills=0, placed=False, direction="right"):
    img = np.full((540, 960, 3), (43, 33, 21), np.uint8)
    _box(img, ANCHOR, COLORS[kind])
    _text(img, kind.upper(), (68, 47), INK, 0.7, 2)
    _text(img, "COST", (313, 46))
    _text(img, "LIFE", (501, 46))
    _text(img, "KILLS", (665, 46))
    _text(img, "/ 120", (818, 46))
    if kind not in VIEWS:
        _text(img, "TEST   /   " + kind.upper(), (285, 298), INK, 1.5, 3)
        return img
    for key, val in zip(("cost", "life", "kills"), (cost, life, kills), strict=True):
        _number(img, ROI[key], val, serial % 3 - 1, 1 + 0.035 * (serial % 5 - 2))
    for y in range(GRID[1]):
        for x in range(GRID[0]):
            high = [x, y] in TILES["high"]
            layer = "high" if high else "ground"
            points = np.int32(
                [
                    np.rint(_point(kind, layer, x + a, y + b))
                    for a, b in [(0, 0), (1, 0), (1, 1), (0, 1)]
                ]
            )
            if high:
                base = points[[3, 2]] + (0, 15)
                cv2.fillConvexPoly(img, np.int32([points[2], points[3], *base]), (62, 42, 25))
            cv2.fillConvexPoly(img, points, (108, 86, 56) if high else (74, 60, 41))
            cv2.polylines(img, [points], True, (145, 120, 88), 1, cv2.LINE_AA)
    if placed:
        cx, cy = np.int32(np.rint(_point(kind, "ground", 2.5, 2.5)))
        cv2.circle(img, (cx, cy), 19, (43, 173, 237), -1, cv2.LINE_AA)
        dx, dy = {"right": (12, 0), "up": (0, -12), "left": (-12, 0), "down": (0, 12)}[direction]
        cv2.arrowedLine(
            img,
            (cx - dx, cy - dy),
            (cx + dx, cy + dy),
            (39, 36, 23),
            4,
            cv2.LINE_AA,
            tipLength=0.45,
        )
    _box(img, ROI["bar"], (55, 44, 30))
    if kind == "battle":
        for idx, i in enumerate([1, 2] if placed else [0, 1, 2]):
            _card(img, i, 60 + idx * 128, ready=i != 2)
    _text(img, "SYNTHETIC    /    B-VISION", (612, 475), (207, 191, 145), 0.57)
    _text(img, f"FRAME  {serial:03}", (612, 500), (178, 160, 125))
    return img


def _sample(image, rect):
    return dict(image=image, rect=rect)


def _profile(folder):
    cfg = dict(
        source="synthetic",
        size=SIZE,
        grid=GRID,
        tiles=TILES,
        roi=ROI,
        revision="fixture-v1",
        views={},
        anchors={},
        operators={},
        occupied=[],
        empty="cal/battle.png",
        references=[],
        digits={},
        landmarks={},
    )
    for kind in COLORS:
        name = f"cal/{kind}.png"
        cfg["references"].append(name)
        save_image(folder / name, _render(kind, 92))
        cfg["anchors"][kind] = _sample(name, ANCHOR)
    for view in VIEWS:
        cfg["views"][view] = {}
        x, y = map(round, _point(view, "ground", 1, 1))
        cfg["landmarks"][view] = [_sample(f"cal/{view}.png", [x - 14, y - 14, 28, 28])]
        for layer in TILES:
            controls = []
            for u, v in [(0, 0), (8, 0), (8, 4), (0, 4), (4, 2), (6, 3)]:
                px, py = _point(view, layer, u, v)
                controls.append([u, v, round(px), round(py)])
            cfg["views"][view][layer] = controls
    for direction in ("up", "right", "down", "left"):
        name = f"cal/marker-{direction}.png"
        save_image(folder / name, _render("battle", 93, placed=True, direction=direction))
        cfg["occupied"].append(dict(image=name, tile=[2, 2], direction=direction))
    cfg["ready"] = _sample(cfg["empty"], [69, 511, 90, 6])
    for i, name in enumerate(OPS):
        cfg["operators"][name] = dict(
            layer="ground" if i == 0 else "high",
            icon=_sample(cfg["empty"], [66 + 128 * i, 433, 48, 48]),
            center=[51, 39],
            ready_offset=[3, 78],
            cost_rect=[50, 2, 54, 42],
            range=[[1, 0], [2, 0], [1, 1], [1, -1], [2, -1], [2, 1]],
        )
    # 独立的字体标定表，故意不复用任意评测帧。
    sheet = np.zeros((540, 960, 3), np.uint8)
    for i in range(10):
        refs = cfg["digits"][str(i)] = []
        for row, scale in enumerate((0.9, 1.0, 1.1)):
            rect = [48 + i * 78, 100 + row * 64, 54, 48]
            _number(sheet, rect, i, scale=scale)
            refs.append(_sample("cal/digits.png", rect))
    save_image(folder / "cal/digits.png", sheet)
    return cfg


def _write(folder, name, obj):
    (folder / name).write_text(
        json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def generate(folder):
    """写入一个新目录。图像与标注分离，遮挡的费用仍保留原始真值。"""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=False)
    cfg = _profile(folder)
    _write(folder, "profile.json", cfg)
    frames, centers = [], []
    costs = [24, 16, 0, 8, 9, 10, 12, 15, 18, 21, 29, 33, 47, 53, 64, 72, 76, 81, 90, 99]
    rng = np.random.default_rng(20261226)
    for i, cost in enumerate(costs):
        life, kills = 3 - i // 7, i * 6
        img = _render("battle", i, cost, life, kills, placed=i == 1)
        # 不同亮度、字宽、整数平移与轻微 JPEG 失真。第 17 帧完全遮挡费用。
        img = cv2.convertScaleAbs(
            img, alpha=float(rng.uniform(0.95, 1.04)), beta=int(rng.integers(-3, 4))
        )
        if i % 3 == 2:
            img = cv2.imdecode(
                cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])[1], cv2.IMREAD_COLOR
            )
        if i == 16:
            _box(img, ROI["cost"], (71, 59, 39))
        name = f"holdout/{i + 1:02}.png"
        save_image(folder / name, img)
        frames.append(dict(image=name, view="battle", cost=cost, life=life, kills=kills))
    for kind in ("drag", "direction", "win", "loss"):
        image = cv2.convertScaleAbs(_render(kind, 24), alpha=0.96, beta=2)
        save_image(folder / f"holdout/{kind}.png", image)
    for i, tile in enumerate(TILES["ground"] + TILES["high"]):
        view = list(VIEWS)[i % 3]
        layer = "ground" if i < 5 else "high"
        truth = _point(view, layer, tile[0] + 0.5, tile[1] + 0.5) + rng.normal(0, 1.5, 2)
        name = "holdout/01.png" if view == "battle" else f"holdout/{view}.png"
        centers.append(
            dict(image=name, view=view, tile=tile, pixel=np.rint(truth).astype(int).tolist())
        )
    reorder = dict(
        before=frames[0]["image"],
        after=frames[1]["image"],
        name=OPS[1],
        removed=OPS[0],
        before_center=[245, 472],
        after_center=[117, 472],
        tolerance_px=8,
    )
    _write(
        folder,
        "labels.json",
        dict(source=cfg["source"], frames=frames, centers=centers, reorder=reorder),
    )
