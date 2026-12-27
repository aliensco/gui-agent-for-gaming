"""Retrospective check of visible direction chevrons in nine fixed-script videos.

Reads only released MP4 and logs. A confirmed placement does not substitute for a
visible arrow. The existing pilot detector is unchanged. No direction is passed
to it and uncertain frames are never inferred from the gesture.
"""

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

import cv2

from .film import arrow
from .pilot import must
from .transfer_report import sha

SETS = (
    ("fixed6", "fixed-22"),
    ("fixed6", "fixed-24"),
    ("edge3", "edge-24"),
)
DEFAULT = Path("runs/arrow-audit")


def verdict(hits):
    """Report disagreement or insufficient temporal support instead of a guess."""
    directions = {h["direction"] for h in hits}
    if len(directions) > 1:
        return "conflict", None
    pairs = [
        (a, b)
        for a, b in zip(hits, hits[1:])
        if b["index"] == a["index"] + 1 and 0 < b["pts"] - a["pts"] <= 150
    ]
    if not pairs:
        return "unreadable", None
    pick = pairs[len(pairs) // 2][0]
    return pick["direction"], pick


def windows(events, *, include_corners=False):
    start = next(e["t_ms"] for e in events if e["event"] == "recording")
    steps = []
    for e in events:
        if e["event"] == "authorized":
            act = e["action"]
            steps.append(
                dict(
                    step=len(steps) + 1,
                    operator=act["operator"],
                    tile=act["tile"],
                    requested=act["direction"],
                    at=None,
                    origin=None,
                    confirmed=False,
                    attempts=0,
                    hits=[],
                )
            )
        if e["event"] == "geometry" and steps[-1]["at"] is None:
            steps[-1]["origin"] = e["midpoint"]
            if include_corners:
                steps[-1]["corners"] = e["corners"]
        if e["event"] == "dispatch" and e["reason"].startswith("direction-"):
            item = steps[-1]
            must(item["origin"] is not None, "缺少选向框")
            item["attempts"] += 1
            if item["at"] is None:
                item["at"] = e["t_ms"] - start
        if e["event"] == "receipt" and e["ok"]:
            steps[-1]["confirmed"] = True
    return steps


def prepare(folder, *, include_corners=False):
    log, movie = folder / "events.jsonl", folder / "trial.mp4"
    info = json.loads((folder / "video.json").read_text(encoding="utf-8"))
    must(
        info["events_sha256"] == sha(log) and info["clips"][0]["sha256"] == sha(movie),
        "视频或日志已变",
    )
    events = [json.loads(s) for s in log.read_bytes().splitlines()]
    return windows(events, include_corners=include_corners), movie, info["clips"][0]["sha256"]


def frames(movie, steps, lead=1400):
    """Sequential decode by real presentation times, never nominal FPS."""
    active = [s for s in steps if s["at"] is not None]
    must(active and active[0]["at"] >= lead, "缺少搜索窗")
    must(all(a["at"] + lead + 1500 < b["at"] for a, b in zip(active, active[1:])), "搜索窗重叠")
    cap = cv2.VideoCapture(str(movie), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 1])
    must(cap.isOpened(), "不能解码录像")
    k, last = 0, -1
    try:
        while cap.grab():
            t = round(cap.get(cv2.CAP_PROP_POS_MSEC))
            index = int(cap.get(cv2.CAP_PROP_POS_FRAMES)) - 1
            must(t >= last, "时间轴逆序")
            last = t
            while k < len(active) and t > active[k]["at"] + 1500:
                k += 1
            if k == len(active):
                break
            s = active[k]
            if t < s["at"] - lead:
                continue
            ok, image = cap.retrieve()
            must(ok and image.shape == (720, 1280, 3), "选向帧读取失败")
            yield s, t, index, image
    finally:
        cap.release()
    must(last >= active[-1]["at"] + 1500, "视频未覆盖末次选向")


def crop(image, box):
    x, y, w, h = box
    u, v = x + w // 2, y + h // 2
    return image[max(0, v - 68) : v + 68, max(0, u - 68) : u + 68].copy()


def decode(folder, target, label):
    steps, movie, digest = prepare(folder)
    crops = {}
    for s, t, index, image in frames(movie, steps):
        hit = arrow(image, s["origin"])
        if hit:
            s["hits"].append(dict(index=index, pts=t, **hit))
            crops[index] = crop(image, hit["box"])
    for step in steps:
        hits = step.pop("hits")
        observed, chosen = verdict(hits)
        step.update(
            cohort=label,
            slot=folder.name,
            hits=len(hits),
            detection_counts=dict(Counter(x["direction"] for x in hits)),
            observed=observed if step["at"] is not None else "not_sent",
            match=observed == step["requested"] if chosen else None,
            pts_ms=chosen["pts"] if chosen else None,
            video_index=chosen["index"] if chosen else None,
            box=chosen["box"] if chosen else None,
            video_sha256=digest,
        )
        if chosen and step["step"] == 1 and label.endswith("24"):
            data = cv2.imencode(".jpg", crops[chosen["index"]], [cv2.IMWRITE_JPEG_QUALITY, 95])[1]
            (target / (folder.name + ".jpg")).write_bytes(data.tobytes())
    return steps


def summarize(data):
    return {
        "placements": len(data),
        "sent": sum(r["at"] is not None for r in data),
        "readable": sum(r["match"] is not None for r in data),
        "match": sum(r["match"] is True for r in data),
        "joint_first": sum(
            r["match"] is True and r["confirmed"] and r["attempts"] == 1 for r in data
        ),
    }


def main(out):
    cv2.setNumThreads(1)
    out.mkdir(exist_ok=False, parents=True)
    results = []
    for cohort, stem in SETS:
        for i in range(1, 4):
            f = Path("runs", cohort, "runs", f"{stem}-{i}")
            steps = decode(f, out, stem)
            print(f.name, summarize(steps), flush=True)
            results.extend(steps)
    report = {stem: summarize([r for r in results if r["cohort"] == stem]) for _, stem in SETS}
    first = [r for r in results if r["cohort"].endswith("24") and r["step"] == 1]
    must(
        len(first) == 6
        and all(
            (r["operator"], r["tile"], r["requested"]) == ("讯使", [1, 3], "up") for r in first
        ),
        "首步不一致",
    )
    report["2-4-first"] = summarize(first)
    with (out / "measurements.csv").open("x", encoding="utf-8-sig", newline="") as stream:
        w = csv.DictWriter(stream, fieldnames=list(results[0]))
        w.writeheader()
        w.writerows(results)
    for name, value in (("measurements", results), ("summary", report)):
        (out / (name + ".json")).write_text(
            json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    lines = [
        "# 画面里的箭头与指令是否一致",
        "",
        "逐局核对九个固定脚本的主录屏。使用早期 1-7 录像的白色粗箭头检测函数，不改阈值。只以选向框四角均值为中心，用亮度、连通域形状和中心偏移求方向，检测时不读期望朝向。对首次选向指令，按录像请求时刻估算视频时间，搜索前 1400 到后 1500 毫秒。",
        "",
        "仅当同一方向至少连续两帧出现、间隔不超过 150 毫秒且窗内没有相互矛盾的方向时认定可读。没有派发、冲突、证据不足分别记录。一次到位还要求只有一次选向手势且落地回执通过。读数对应界面显示的手势方向，不证明之后角色一直存活或朝某个敌人攻击。",
        "",
        "|条件|放置|已发选向|箭头可读|方向相符|一次到位且方向相符|",
        "|---|---:|---:|---:|---:|---:|",
    ]
    lines += ["|" + "|".join(map(str, [k, *v.values()])) + "|" for k, v in report.items()]
    lines += [
        "",
        "最后一行是前面两类 2-4 的首步子集。六局都是讯使在 (1, 3) 朝上，第二类仅第七步检测不同。首步证据独立于该局能否完成第七步。以下按三次原脚本、三次选向复测的顺序排列。",
        "",
        "|局号|视频时间 / 秒|箭头局部|界面方向|回执|",
        "|---|---:|---|---|---|",
    ]
    for r in first:
        slot = r["slot"]
        thumb, t = "—", "—"
        if r["pts_ms"] is not None:
            thumb = f"![{slot}]({slot}.jpg)"
            t = f"{r['pts_ms'] / 1000:.3f}"
        lines.append(
            f"|{slot}|{t}|{thumb}|{r['observed']}|{'通过' if r['confirmed'] else '未确认'}|"
        )
    lines += [
        "",
        "见 [逐次记录](measurements.csv)。完整证据包可在根目录运行 python -B -m ark.arrow_audit --out review/arrows 独立重算。下载的提交版仅保留测量与样例裁块。",
    ]
    (out / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT)
    main(parser.parse_args().out)
