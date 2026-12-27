"""Post-hoc CV check: repeat the same eight-step 2-4 script, changing only a visual fallback."""

import argparse
import contextlib
import math
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from . import clip_geometry, edge_face, fixed_practice, formal, study
from .pilot import must
from .transfer_report import sha

ROOT = Path("runs/edge3")
PRIVATE = Path("data/edge3-private")
SLOTS = {f"edge-24-{i}": "2-4" for i in range(1, 4)}
STAGE = "2-4"
PROTOCOL = "edge-cv-24-v1"
ORIGINAL = edge_face.edge_face
CONFIG = fixed_practice._config
TICKET = fixed_practice.ticket


def registration():
    return dict(
        target=[739, 516],
        step=7,
        tile=[4, 5],
        min_edge_support=0.98,
        max_error_px=12,
        image_algorithm=sha(Path(clip_geometry.__file__)),
        detector="white-edges-hough-huber-v1",
    )


def measure(im, dest):
    """The secondary estimator is allowed only at the registered target and on one white outline."""
    params = registration()
    must(list(dest) == params["target"], "非目标格")
    g = clip_geometry.estimate(im)
    must(g and g["clipped"] and g["support"] >= params["min_edge_support"], "白线支撑不足")
    # Require exactly the bottom vertex to be offscreen and a red cancel control.
    p = np.asarray(g["corners"])
    must(
        720 < p[2, 1] < 870
        and all(0 < y < 719 for y in p[[0, 1, 3], 1])
        and all(0 < x < 1279 for x in p[:, 0]),
        "非单点下沿裁切",
    )
    b, gc, r = cv2.split(im[301:375, 512:576].astype(np.int16))
    must(
        ((r > 100) & (r > 2 * b) & (r > 2 * gc)).mean() > 0.28
        and (im[301:375, 512:576].min(axis=2) > 230).sum() > 80,
        "缺少选向界面",
    )
    mid = p.mean(axis=0).tolist()
    dist = math.dist(mid, dest)
    must(dist <= params["max_error_px"], "拟合中心超限")
    return dict(
        corners=g["corners"],
        midpoint=mid,
        requested=list(dest),
        offset_px=round(dist, 3),
        limit_px=params["max_error_px"],
        aligned=True,
        method=params["detector"],
        support=g["support"],
    )


def fallback(im, dest):
    try:
        return ORIGINAL(im, dest)
    except ValueError:
        return measure(im, dest)


def ticket(slot):
    return dict(TICKET(slot), clipped_outline=registration())


def config(stage):
    return dict(CONFIG(stage), clipped_outline=registration())


@contextlib.contextmanager
def protocol():
    with (
        patch.multiple(
            fixed_practice,
            ROOT=ROOT,
            PRIVATE=PRIVATE,
            SLOTS=SLOTS,
            PLANS={STAGE: fixed_practice.PLANS[STAGE]},
            PROTOCOL=PROTOCOL,
            ticket=ticket,
            _config=config,
        ),
        patch.object(edge_face, "edge_face", fallback),
    ):
        yield


def initialize():
    base = fixed_practice.ROOT
    old = study._unlock(base / "study.json")
    must(
        not ROOT.exists() and not PRIVATE.exists() and old == fixed_practice.schedule(),
        "原脚本记录或输出目录异常",
    )
    for slot in SLOTS:
        previous = slot.replace("edge-", "fixed-")
        folder = base / "runs" / previous
        must(
            study._read(folder / "result.json") == fixed_practice._result(previous),
            "旧版回执不一致",
        )
        with protocol():
            must(ticket(slot)["plan"] == old["slots"][previous]["plan"], "不可改动脚本")
    with protocol():
        return fixed_practice.initialize()


def measured(slot):
    folder = ROOT / "runs" / slot
    lines = study._timeline(folder / "events.jsonl")
    count = 0
    last = None
    for event in lines:
        if event["event"] == "frame":
            last = event["image"]
        if event["event"] == "authorized":
            action = event["action"]
        if event["event"] == "geometry" and "method" in event:
            must(
                last.endswith("-selector.png")
                and action["operator"] == "棘刺"
                and action["tile"] == [4, 5],
                "错误的回退时机",
            )
            im = cv2.imdecode(np.frombuffer((folder / last).read_bytes(), np.uint8), 1)
            g = measure(im, event["requested"])
            must(all(event[k] == v for k, v in g.items()), "拟合复算不一致")
            count += 1
    must(count <= 1, "重复回退")
    return count


def report():
    with protocol(), fixed_practice.round2.profile():
        doc = fixed_practice.report()
        for row in doc["rows"]:
            must(
                study._read(ROOT / "runs" / row["slot"] / "settings.json") == config(STAGE),
                "复测参数有变化",
            )
            row["fallbacks"] = measured(row["slot"])
    return doc


def run(slots):
    with protocol():
        fixed_practice.run(slots)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cmd = cli.add_subparsers(dest="action", required=True)
    cmd.add_parser("init")
    r = cmd.add_parser("run")
    r.add_argument("--practice", action="store_true", required=True)
    r.add_argument("--slots", nargs="+", choices=SLOTS, required=True)
    q = cmd.add_parser("report")
    q.add_argument("--out", type=Path)
    opt = cli.parse_args()
    if opt.action == "init":
        print(study._digest(study._json(initialize())))
    elif opt.action == "run":
        run(opt.slots)
    else:
        doc = report()
        if opt.out:
            formal.write(opt.out, doc)
        print(study._json(doc["groups"]))
