"""复算相机投影的同帧对照。只读本地事件与带摘要的演习原图，输出匿名计数。"""

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from ark import round2_maps as maps
from ark.formal import sha
from ark.formal_nav import load
from ark.pilot import must
from evolution.d_camera import Calibration

# 两批对照记录中出现的高台干员，只用于解释历史动作的格子高度。
HIGH = {
    "克洛丝",
    "能天使",
    "艾雅法拉",
    "夜莺",
    "新约能天使",
    "荒芜拉普兰德",
    "Mon3tr",
    "澄闪",
    "维什戴尔",
}


def replay(file):
    events = list(map(json.loads, file.read_text(encoding="utf-8").splitlines()))
    stage = events[0]["stage"]
    solver = Calibration(maps, stage)
    images = {e["image"]: e["sha256"] for e in events if e["event"] == "frame"}
    stats = Counter()
    action = None
    pairs = []

    def picture(name):
        must(Path(name).name == name, "需要局内图像文件名")
        p = file.parent / name
        must(sha(p) == images[name], "回放原图摘要异常")
        return load(p)

    def locate(image, tile, high, view):
        with patch.dict(maps.VIEWS, {stage: view}):
            return maps.locate(stage, image, tile, high)

    for e in events:
        if e["event"] == "authorized":
            action = e["action"]
            tile = action["tile"]
            high = action["operator"] in HIGH
            im = picture(e["image"])
            view = solver.selected or solver.start
            stats["before_occupied"] += int(locate(im, tile, high, solver.start))
            stats["after_occupied"] += int(locate(im, tile, high, view))
            pairs.append([False, False])
        elif e["event"] == "receipt":
            must(action is not None and e["action"] == action, "回执不匹配")
            im = picture(e["image"])
            # 同一次下发的多次回执最多计一次，只改变投影。换人需原事件确认。
            if e["absent"] and (
                e["after"].get("slots") == e["before"]["slots"] - 1
                or (e.get("exchange") and e["ok"])
            ):
                for i, camera in enumerate([solver.start, view]):
                    if locate(im, tile, high, camera):
                        pairs[-1][i] = True
            if e["ok"]:
                solver.observe(im, tile, high)

    return dict(
        stage=stage,
        switched=int(solver.selected is not None),
        attempts=len(pairs),
        before=sum(a for a, b in pairs),
        after=sum(b for a, b in pairs),
        gained=pairs.count([False, True]),
        lost=pairs.count([True, False]),
        before_occupied=stats["before_occupied"],
        after_occupied=stats["after_occupied"],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("roots", nargs="+", type=Path, help="原始演习日志所在目录")
    args = parser.parse_args()
    files = sorted({p.resolve() for root in args.roots for p in root.rglob("events.jsonl")})
    if not files:
        parser.error("未找到 events.jsonl")
    rows = sorted((replay(p) for p in files), key=lambda row: row["stage"])
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)


if __name__ == "__main__":
    main()
