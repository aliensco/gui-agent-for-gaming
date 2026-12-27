"""Post-study visual probes for a near-empty ally health strip and a recurring ranged threat.

Only the independent 2-4 engineering check uses these probes. Do not modify old results.
"""

import math
from functools import cache
from pathlib import Path

import cv2
import numpy as np

from . import field_guide, round2
from . import round2_maps as maps
from .pilot import must
from .transfer_report import sha

REF = Path("runs/round2c/runs/test-F2")
SAMPLES = {
    "013-view.png": "a45905861647d4b8a7a487a707e8dc482046bfba6167a75dc8a89bfb59d35329",
    "028-view.png": "f40ce0327b159876d266d6136ce1c4a6cbbda7de30121608ee0a0babf6aa3edf",
}
THRESHOLD = 0.65
RISK = 2.5


@cache
def templates():
    samples = []
    for filename, checksum in SAMPLES.items():
        p = REF / filename
        must(sha(p) == checksum, "敌人参考图发生变化")
        samples.append(round2.load(p)[91:177, 407:469].copy())
    return samples


def threats(im, stage):
    """Find one best match per pose and project its feet to an adjacent road center."""
    must(im.shape == (720, 1280, 3), "画面尺寸有变")
    surface = maps.TERRAIN[stage]
    roads = [(x, y) for y, row in enumerate(surface) for x, t in enumerate(row) if t in ".R_"]
    cells = {xy: maps.center(stage, *xy) for xy in roads}
    found = {}
    for idx, template in enumerate(templates()):
        scores = cv2.matchTemplate(im[78:583], template, cv2.TM_CCOEFF_NORMED)
        _, value, _, (x, y) = cv2.minMaxLoc(scores)
        if value < THRESHOLD:
            continue
        y += 78
        h, w = template.shape[:2]
        b, g, r = cv2.split(im[y : y + h, x : x + w].astype(np.int16))
        if ((r > 82) & (r >= 2 * g) & (r >= 2 * b)).mean() < 0.035:
            continue
        feet = x + w / 2, y + h - 9
        xy = min(roads, key=lambda t: math.dist(cells[t], feet))
        if math.dist(feet, cells[xy]) > 48 or value <= found.get(xy, {}).get("similarity", 0):
            continue
        found[xy] = dict(tile=list(xy), similarity=round(value, 4), box=[x, y, w, h], pose=idx)
    return list(found.values())


def strip(im, stage, tile, high):
    """HP drains on the right. Anchor the left edge of the cyan strip, not its centroid."""
    x, y = maps.center(stage, *tile, high=high)
    x0, y0 = max(x - 55, 0), max(y + 13, 75)
    roi = im[y0 : min(y + 62, 588), x0 : min(1280, x + 58)]
    if not roi.size:
        return None
    mask = cv2.inRange(roi, (205, 162, 80), (251, 216, 142))
    solid = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((2, 5), np.uint8))
    choices = []
    for a, b, w, h, area in cv2.connectedComponentsWithStats(solid, 8)[2][1:].tolist():
        if (
            5 <= w <= 91
            and 3 <= h <= 8
            and area >= w * h * 0.88
            and abs(x0 + a - (x - 40)) <= 8
            and abs(y0 + b + 0.5 * h - (y + 36)) <= 13
        ):
            choices.append(dict(x=x0 + a, y=y0 + b, w=w, h=h))
    return choices[0] if len(choices) == 1 else None


def visible(im, stage, a):
    high = a["operator"] in round2.HIGH
    return maps.locate(stage, im, a["tile"], high) or strip(im, stage, a["tile"], high) is not None


def red_area(im):
    b, g, r = cv2.split(im[643:706].astype(np.int16))
    return int(((r > 60) & (r > g * 2 + 18) & (r > b * 1.6 + 12)).sum())


def exchange(stage, confirmed, before, after):
    """A proposed exchange still requires two matching frames in Transfer.deploy."""
    if red_area(after) - red_area(before) < 1800:
        return {}
    left = [a for a in confirmed if visible(before, stage, a) and not visible(after, stage, a)]
    if len(left) != 1:
        return {}
    return dict(
        exchange=dict(
            departed=left[0], before_visible=True, after_visible=False, cooldown_added=True
        )
    )


def protect(snapshot, stage, im, deployed):
    if snapshot is None:
        return
    hud, state, board = snapshot
    danger = threats(im, stage)
    # Calibrated caution radius. It is not claimed to be the enemy's actual range.
    bad = {
        tuple(pos[:2])
        for sites in maps.EXTRA_SITES[stage][:2]
        for pos in sites
        if any(math.dist(pos[:2], item["tile"]) <= RISK for item in danger)
    }
    # Before an enemy sprite is visible the gates are the only spatial evidence.
    gates = maps.MAPS[stage][2]
    blocked = []
    for name, tiles in list(board["legal"].items()):
        if name in round2.HIGH or name == "讯使":
            safe = [
                t
                for t in tiles
                if tuple(t) not in bad
                and (name != "讯使" or deployed or all(math.dist(t, gate) > RISK for gate in gates))
            ]
            if not safe and name == "讯使":
                continue
            if len(safe) < len(tiles):
                blocked.append([name, [t for t in tiles if t not in safe]])
            if safe:
                board["legal"][name] = safe
            else:
                del board["legal"][name]
    state["cards"] = [c for c in state["cards"] if c["name"] in board["legal"]]
    # Keep all affordable safe candidates. The model still decides between locations.
    can_hit = []
    for name, legal in board["legal"].items():
        if name not in field_guide.RANGES or name == "夜莺":
            continue
        for site in maps.EXTRA_SITES[stage][1]:
            if list(site[:2]) not in legal:
                continue
            area = field_guide.footprint(site, name)
            targets = [e["tile"] for e in danger if tuple(e["tile"]) in area]
            if targets:
                can_hit.append([name, list(site[:2]), targets])
    low = []
    for a in deployed:
        hp = strip(im, stage, a["tile"], a["operator"] in round2.HIGH)
        if hp and hp["w"] < 25:
            low.append([a["operator"], hp["w"]])
    board["description"] = board["description"].replace(
        "最多八人", "同时最多八人，减员后可用尚未部署的干员补位"
    )
    board["description"] += (
        f" 识别到的远程威胁[格,相似度]{[[r['tile'], r['similarity']] for r in danger]}，仅作提示。"
        f"已过滤靠近威胁的脆弱部署候选{blocked}。安全射位能打到威胁的组合[人,格,威胁格]{can_hit}。"
        f"短血条[角色,像素宽]{low}。已有阻挡时优先在安全距离消灭施法者。"
        "没有匹配不表示没有敌人。有敌方术师时及时保障治疗和防线。"
    )
    return snapshot


def scene(stage, im, deployed, digest):
    return protect(field_guide.scene(stage, im, deployed, digest), stage, im, deployed)
