"""可选的逐门地面预警和无人机提示。只增加观察，不选择干员或修改动作。"""

import argparse
import json
from collections import deque
from contextlib import contextmanager
from functools import cache, wraps
from math import dist
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from ark import round2_maps as maps

PASSABLE = ".hgdf_RB"
BANK = Path(__file__).with_name("d_alert_filters.npz")


@cache
def _kernels():
    airborne, ground = [], []
    with np.load(BANK, allow_pickle=False) as data:
        for name in data.files:
            tag, _, x, y = name.split("_")
            kernel = data[name]
            if tag == "air":
                airborne.append(kernel)
            else:
                kind = {"para": "空降兵", "hidden": "潜伏者"}[tag]
                ground.append((kind, kernel, int(x), int(y)))
    return airborne, ground


def _to_door(road, doors, start):
    """四步内最近的门。等长时按关卡原有的门顺序决胜。"""
    todo = deque([(start,)])
    seen = {start}
    options = {}
    while todo:
        path = todo.popleft()
        x, y = path[-1]
        if (x, y) in doors:
            options[x, y] = path
        elif len(path) < 5:
            for nxt in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if nxt in road and nxt not in seen:
                    seen.add(nxt)
                    todo.append((*path, nxt))
    return min((options[d] for d in doors if d in options), key=len, default=None)


def _air(image, kernels):
    top = 80
    im = cv2.cvtColor(
        cv2.resize(image[top:580], (640, 250), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY
    )
    hits = []
    im = im.astype(np.float32)
    for tmp in kernels:
        h, w = tmp.shape
        scores = cv2.matchTemplate(im, tmp, cv2.TM_CCOEFF_NORMED)
        for _ in range(6):
            _, value, _, (x, y) = cv2.minMaxLoc(scores)
            if value < 0.765:
                break
            scores[max(0, y - h) : y + h, max(0, x - w) : x + w] = -1
            u, v = 2 * x + w, 2 * y + h + top
            body = image[v - 4 : v + 16, u - 4 : u + 20]
            b, g, r = cv2.split(body.astype(np.int16))
            if ((r > 90) & (r > 2 * g) & (r > 2 * b)).sum() < 12:
                continue
            if any(abs(u - a) + abs(v - b) < 55 for a, b, _ in hits):
                continue
            hits.append((u, v, round(value, 3)))
    return hits


def _ground(stage, image, allies, kernels):
    doors = maps.MAPS[stage][1]
    road = {
        (x, y)
        for y, row in enumerate(maps.TERRAIN[stage])
        for x, ch in enumerate(row)
        if ch in PASSABLE
    }
    centers = {t: maps.center(stage, *t) for t in road}
    px, py = zip(*(centers[t] for t in doors))
    x0 = max(0, min(px) - 465)
    y0 = max(80, min(py) - 400)
    rgb = image[y0 : min(max(py) + 302, 590), x0 : min(max(px) + 465, 1280)]
    gray = cv2.cvtColor(
        cv2.resize(rgb, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY
    )
    plane = gray.astype(np.float32)
    best = {}
    occupied = {tuple(a["tile"]) for a in allies if a["visible"] and tuple(a["tile"]) in road}
    for kind, tmp, dx, dy in kernels:
        match = cv2.matchTemplate(plane, tmp, cv2.TM_CCOEFF_NORMED)
        for _ in range(len(doors) + 1):
            _, v, _, (x, y) = cv2.minMaxLoc(match)
            if v < (0.64 if kind == "空降兵" else 0.70):
                break
            match[max(0, y - 15) : y + 15, max(0, x - 14) : x + 14] = -1
            fx, fy = x0 + 2 * x + dx, y0 + 2 * y + dy
            p = image[max(0, fy - dy) : fy - 6, max(0, fx - dx) : fx + dx]
            if not p.size:
                continue
            if kind == "空降兵":
                mask = cv2.inRange(cv2.cvtColor(p, cv2.COLOR_BGR2HSV), (9, 126, 85), (29, 255, 255))
                if not 0.006 <= cv2.countNonZero(mask) / mask.size <= 0.12:
                    continue
            elif kind == "潜伏者":
                body = gray[y : y + tmp.shape[0], x : x + tmp.shape[1]]
                if (body < 100).mean() < 0.62:
                    continue
            diff, tile = min((dist((fx, fy), p), t) for t, p in centers.items())
            if diff > 60 or tile in doors:
                continue
            path = _to_door(road, doors, tile)
            if not path:
                continue
            key = path[-1]
            risk = (len(path), -v)
            if key in best and risk >= best[key][0]:
                continue
            # 仍保留告警。有可见友方不等于还能多挡一个敌人。
            between = occupied.intersection(path[:-1])
            best[key] = (
                risk,
                dict(
                    kind=kind,
                    score=round(v, 3),
                    tile=tile,
                    door=key,
                    steps=len(path) - 1,
                    ahead=path[1:-1],
                    pending_block=sorted(between),
                    open=not between,
                ),
            )
    return [a for _, a in sorted(best.values(), key=lambda item: item[0])]


class Monitor:
    """每局使用一个实例。同一波连续可见的无人机只触发一次新波提醒。"""

    def __init__(self):
        self.quiet = 15

    def observe(self, stage, im, allies=()):
        if im.shape != (720, 1280, 3) or im.dtype != np.uint8 or stage not in maps.MAPS:
            raise ValueError("需要已登记战场的 1280×720 BGR 原图")
        air, ground = _kernels()
        aircraft = _air(im, air)
        danger = _ground(stage, im, allies, ground)
        onset = bool(aircraft) and self.quiet >= 15
        self.quiet = 0 if aircraft else self.quiet + 1
        return dict(ground=danger, air=aircraft, new_air=onset)

    def enrich(self, snapshot, stage, image, deployed):
        if snapshot is None:
            return None
        hud, state, board = snapshot
        allies = []
        for action in deployed:
            tile = action["tile"]
            if maps.TERRAIN[stage][tile[1]][tile[0]] in PASSABLE:
                allies.append(dict(tile=tile, visible=maps.locate(stage, image, tile, False)))
        evidence = self.observe(stage, image, allies)
        if not evidence["ground"] and not evidence["air"]:
            return snapshot
        message = " 疑似来敌，steps 是到门的估计路程，pending_block 只说明线上有可见友方，仍需核对阻挡。air 给出疑似无人机的像素中心和匹配分数，请检查对空覆盖。"
        return (
            hud,
            state,
            dict(
                board,
                description=board["description"]
                + message
                + json.dumps(evidence, ensure_ascii=False),
            ),
        )


@contextmanager
def warn_on_threats():
    """在项目 profile 内启用，离开当前串行演习后恢复原有场景函数。"""
    from ark import formal, transfer

    monitor = Monitor()

    def with_alerts(fn):
        @wraps(fn)
        def observe(stage, im, deployed, *args, **kwargs):
            return monitor.enrich(fn(stage, im, deployed, *args, **kwargs), stage, im, deployed)

        return observe

    with (
        patch.object(formal, "scene", with_alerts(formal.scene)),
        patch.object(transfer, "scene", with_alerts(transfer.scene)),
    ):
        yield monitor


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stage", choices=maps.TERRAIN)
    cli.add_argument("frames", type=Path, nargs="+")
    args = cli.parse_args()
    monitor = Monitor()
    for path in args.frames:
        im = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        if im is None:
            raise ValueError("无法读取图像")
        print(path.name, json.dumps(monitor.observe(args.stage, im), ensure_ascii=False))
