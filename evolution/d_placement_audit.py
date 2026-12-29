"""复算选向框和一个同时减员案例，只读旧事件和战斗图。"""

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

import cv2
import numpy as np

from ark import edge_face, round2

from .d_placement import confirmed_exchange, extended_face, slot_proof


def load(folder, event):
    name = event["image"]
    if name != Path(name).name or not name.endswith(".png"):
        raise ValueError("无效帧名")
    data = (folder / name).read_bytes()
    if hashlib.sha256(data).hexdigest() != event["sha256"]:
        raise ValueError("原图已改变")
    return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)


def read(folder):
    return list(map(json.loads, (folder / "events.jsonl").read_text(encoding="utf8").splitlines()))


def check(im, dest, edge):
    try:
        return round2.geometry(im, dest)
    except ValueError:
        try:
            return edge(im, dest)
        except ValueError:
            return {}


def selectors(root):
    """从每次拖动收据找目标，完整框优先，统计额外确认与原确认丢失。"""
    for batch in ("night", "coach", "transfer-coach"):
        for record in sorted((root / batch / "games").glob("*/*/*/events.jsonl")):
            folder = record.parent
            pos = None
            for event in read(folder):
                if event["event"] == "dispatch" and event["reason"].startswith("place-"):
                    pos = tuple(event["params"][2:4])
                if (
                    not pos
                    or event["event"] != "frame"
                    or not event["image"].endswith("-selector.png")
                ):
                    continue
                im = load(folder, event)
                original = check(im, pos, edge_face.edge_face)
                extended = check(im, pos, extended_face)
                shifted = (pos[0] - 90, pos[1])
                negative = check(im, shifted, extended_face)
                yield dict(
                    batch=batch,
                    group=folder.parents[1].name,
                    stage=folder.parent.name,
                    run=folder.name,
                    frame=event["image"],
                    sha256=event["sha256"],
                    x=pos[0],
                    y=pos[1],
                    before=int(original.get("aligned", False)),
                    after=int(extended.get("aligned", False)),
                    recovered=extended.get("reconstructed", ""),
                    error_px=extended.get("offset_px", ""),
                    shifted=int(negative.get("aligned", False)),
                )
                pos = None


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


def exchange(folder):
    """只复算 2-6 留下的错误回执。卡片消失取自原卡栏识别记录。"""
    events = read(folder)
    frames = {e["image"]: e for e in events if e["event"] == "frame"}
    auth = next(
        e for e in events if e["event"] == "authorized" and e["image"] == "112-frozen-pre-drop.png"
    )
    action = auth["action"]
    dropped = next(e for e in events[events.index(auth) + 1 :] if e["event"] == "paused_drop")
    if dropped["before"] != auth["hud"] or action["operator"] != "维什戴尔":
        raise ValueError("原部署与暂停回执不符")
    price = json.loads((folder / "condition.json").read_text(encoding="utf8"))["prices"][
        action["operator"]
    ]
    frozen = [
        load(folder, frames[n]) for n in (auth["image"], "114-frozen-feedback.png", "115-held.png")
    ]
    if not all(play_icon(im) for im in frozen):
        raise ValueError("回执未处于暂停状态")
    before, post, held = map(round2.read_hud, frozen)
    if before != auth["hud"] or post != dropped["after"]:
        raise ValueError("暂停前后 HUD 与原记录不符")
    proof = slot_proof(before, post, held, price, absent=dropped["absent"])
    previous = False
    for name in ("117-feedback.png", "118-feedback.png"):
        log = next(e for e in events if e["event"] == "receipt" and e["image"] == name)
        im = load(folder, frames[name])
        now = round2.read_hud(im)
        if log["action"] != action or now != log["after"]:
            raise ValueError("动作或落地帧变化")
        previous, passed = confirmed_exchange(
            proof,
            before,
            held,
            now,
            absent=log["absent"],
            located=round2.maps.locate("2-6", im, action["tile"], True),
            playing=round2.practice(im),
            previous=previous,
        )
        yield dict(frame=name, cost=now["cost"], slots=now["slots"], before=log["ok"], after=passed)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("--exchange", action="store_true")
    args = cli.parse_args()
    cv2.setNumThreads(1)
    rows = list(
        exchange(args.root / "night/games/door-stars-drop/2-6/1")
        if args.exchange
        else selectors(args.root)
    )
    if not rows:
        raise ValueError("没有对应的留档")
    output = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    output.writeheader()
    output.writerows(rows)
