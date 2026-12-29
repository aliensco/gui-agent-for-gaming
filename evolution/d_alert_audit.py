"""离线复核历史观察的首次告警和逐帧一致性。只输出计数，不上传原图。"""

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

import cv2
import numpy as np

from .d_alerts import Monitor


def compare(folder):
    stage = folder.parent.name
    events = list(
        map(json.loads, (folder / "events.jsonl").read_text(encoding="utf8").splitlines())
    )
    sources = {r["image"]: r["sha256"] for r in events if r["event"] == "frame"}
    monitor = Monitor()
    screens = [r for r in events if r["event"] == "screen"]
    if not screens:
        raise ValueError("无观察帧")
    old, new = [], []
    control = json.loads((folder / "condition.json").read_text(encoding="utf8"))["control"]
    ground_on = control["radar"]
    if not control["air"]:
        raise ValueError("历史局未开启对空")
    different = []
    extra_ground = 0
    for row in screens:
        path = folder / row["image"]
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != sources[path.name]:
            raise ValueError("原图已变化")
        result = monitor.observe(stage, cv2.imdecode(np.frombuffer(raw, np.uint8), 1))

        def signature(air, ground):
            # 仅比较是否检出空中威胁及各门的地面类型，不比较置信分或阻挡状态。
            return bool(air), sorted((e["kind"], tuple(e["door"])) for e in ground if "door" in e)

        a = signature(row["air"], row["alerts"])
        b = signature(result["air"], result["ground"] if ground_on else [])
        if not ground_on and result["ground"]:
            extra_ground += 1
        if a != b:
            different.append(str(row["frame_id"]))
        if any(a):
            old.append(row["frame_id"])
        if any(b):
            new.append(row["frame_id"])
    return dict(
        group=folder.parents[1].name,
        stage=stage,
        run=folder.name,
        frames=len(screens),
        original=len(old),
        replay=len(new),
        ground_on=int(ground_on),
        extra_ground_when_off=extra_ground,
        different=len(different),
        changed_frames=" ".join(different),
        first_original=old[0] if old else "",
        first_replay=new[0] if new else "",
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("games", type=Path)
    args = cli.parse_args()
    cv2.setNumThreads(1)
    rows = [
        compare(args.games / group / stage / str(run))
        for group, stage, count in (
            ("pilot-air", "2-4", 1),
            ("pilot-air", "2-6", 1),
            ("pilot-air", "3-1", 2),
            ("pilot-radar", "2-6", 2),
        )
        for run in range(1, count + 1)
    ]
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
