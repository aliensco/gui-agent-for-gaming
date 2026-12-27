"""Offline paired comparison of the pilot and geometric direction detectors."""

import argparse
import csv
import json
from pathlib import Path

import cv2

from . import arrow_audit, arrow_shape, film
from .pilot import must
from .transfer_report import sha

DEV = arrow_audit.SETS
TRANSFER = (("guide9", "guide-31"), ("lanes3", "lane-31"))
FILES = ("arrow_shape", "arrow_audit", "arrow_review", "film")
DEFAULT = arrow_audit.DEFAULT / "shape"


def protocol():
    return {
        "development": [s for _, s in DEV],
        "transfer": [s for _, s in TRANSFER],
        "positive_ms": [-1400, 1500],
        "early_ms": [-6400, -3500],
        "sha256": {f: sha(Path(__file__).with_name(f + ".py")) for f in FILES},
    }


def observe(folder, out, group):
    items, movie, digest = arrow_audit.prepare(folder, include_corners=True)
    crops = {}
    for item in items:
        item.update(early=[], pilot=[], n_early=0, n_search=0)
    for r, t, index, frame in arrow_audit.frames(movie, items, lead=6400):
        delay = t - r["at"]
        if -3500 < delay < -1400:
            continue
        negative = delay <= -3500
        r["n_early" if negative else "n_search"] += 1
        hit = arrow_shape.detect(frame, r["corners"])
        if hit:
            r["early" if negative else "hits"].append(dict(index=index, pts=t, **hit))
            if not negative:
                crops[index] = arrow_audit.crop(frame, hit["box"])
        if not negative:
            pilot = film.arrow(frame, r["origin"])
            if pilot:
                r["pilot"].append(dict(index=index, pts=t, **pilot))
    rows = []
    for r in items:
        if r["at"] is None:
            continue
        must(r["n_search"] >= 2 and r["n_early"] >= 2, "没有足够的对照帧")
        new, selected = arrow_audit.verdict(r["hits"])
        old, previous = arrow_audit.verdict(r["pilot"])
        early, false = arrow_audit.verdict(r["early"])
        crop = ""
        if selected:
            crop = f"{folder.name}-{r['step']:02}.jpg"
            jpg = cv2.imencode(".jpg", crops[selected["index"]], [cv2.IMWRITE_JPEG_QUALITY, 93])
            must(jpg[0], "裁块编码失败")
            (out / crop).write_bytes(jpg[1].tobytes())
        rows.append(
            dict(
                group=group,
                slot=folder.name,
                step=r["step"],
                operator=r["operator"],
                tile=r["tile"],
                sent_ms=r["at"],
                swipes=r["attempts"],
                confirmed=r["confirmed"],
                requested=r["requested"],
                pilot=old,
                shape=new,
                early=early,
                n_search=r["n_search"],
                n_early=r["n_early"],
                shape_hits=len(r["hits"]),
                pilot_hits=len(r["pilot"]),
                early_hits=len(r["early"]),
                pilot_ms=previous["pts"] if previous else None,
                shape_ms=selected["pts"] if selected else None,
                shape_index=selected["index"] if selected else None,
                early_ms=false["pts"] if false else None,
                crop=crop,
                video_sha256=digest,
            )
        )
    return rows


def summarize(rows):
    result = {"sent": len(rows)}
    for method in ("pilot", "shape"):
        result[method + "_read"] = sum(r[method] in arrow_shape.DIRECTIONS for r in rows)
        result[method + "_agree"] = sum(r[method] == r["requested"] for r in rows)
    result["early_read"] = sum(r["early"] in arrow_shape.DIRECTIONS for r in rows)
    return result


def check(rows, baseline):
    earlier = {(r["slot"], r["step"]): r for r in baseline if r["at"] is not None}
    tested = set()
    for r in rows:
        key = r["slot"], r["step"]
        must(key not in tested, "重复选向")
        tested.add(key)
        if r["group"] == "development":
            ref = earlier.pop(key)
            must(
                (r["sent_ms"], r["pilot"], r["pilot_ms"], r["video_sha256"], r["requested"])
                == (
                    ref["at"],
                    ref["observed"],
                    ref["pts_ms"],
                    ref["video_sha256"],
                    ref["requested"],
                ),
                "原检测器输出发生变化",
            )
    must(not earlier, "缺少固定脚本的选向记录")
    return {
        group: summarize([r for r in rows if r["group"] == group])
        for group in ("development", "transfer")
    }


def run(out, frozen):
    cv2.setNumThreads(1)
    expected = json.loads(frozen.read_text(encoding="utf-8"))
    must(expected["protocol"] == protocol(), "复测代码与冻结记录不一致")
    out.mkdir(exist_ok=False, parents=True)
    rows = []
    for group, sources in (("development", DEV), ("transfer", TRANSFER)):
        for cohort, stem in sources:
            for i in range(1, 4):
                folder = Path("runs", cohort, "runs", f"{stem}-{i}")
                result = observe(folder, out, group)
                rows.extend(result)
                print(folder.name, summarize(result), flush=True)
    baseline = json.loads((arrow_audit.DEFAULT / "measurements.json").read_text(encoding="utf-8"))
    report = check(rows, baseline)
    must(expected["protocol"] == protocol(), "复测期间代码变化")
    with (out / "pairs.csv").open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    for name, obj in (("pairs", rows), ("summary", report)):
        (out / (name + ".json")).write_text(
            json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print(report, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--frozen", type=Path, default=arrow_audit.DEFAULT / "frozen.json")
    args = parser.parse_args()
    run(args.out, args.frozen)
