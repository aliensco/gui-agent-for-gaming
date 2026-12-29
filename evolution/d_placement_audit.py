"""复算边缘选向框，只读旧事件和战斗图。"""

import argparse
import csv
import hashlib
import json
import sys
from functools import partial
from pathlib import Path

import cv2
import numpy as np

from ark import edge_face, round2

from .d_placement import extended_face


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


def selectors(root, *, wide=False, bar_corner=False):
    """从每次拖动收据找目标，完整框优先，统计额外确认与原确认丢失。"""
    baseline = extended_face if wide else edge_face.edge_face
    candidate = partial(extended_face, wide=True) if wide else extended_face
    if bar_corner:
        baseline = partial(extended_face, wide=wide)
        candidate = partial(extended_face, wide=wide, bar_corner=True)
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
                original = check(im, pos, baseline)
                extended = check(im, pos, candidate)
                shifted = (pos[0] - 90, pos[1])
                negative = check(im, shifted, candidate)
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


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("--wide", action="store_true", help="对照原有边缘恢复和新增的右侧大选向框恢复")
    cli.add_argument(
        "--bar-corner", action="store_true", help="只比较是否分离卡栏白线，wide 在两组保持一致"
    )
    args = cli.parse_args()
    cv2.setNumThreads(1)
    rows = list(selectors(args.root, wide=args.wide, bar_corner=args.bar_corner))
    if not rows:
        raise ValueError("没有对应的留档")
    output = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    output.writeheader()
    output.writerows(rows)
