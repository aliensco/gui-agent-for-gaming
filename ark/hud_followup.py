"""Follow-up HUD reading at two preselected times in the second study.

Build the label sheets before running score. Only filenames, event times and frame
hashes go into the sampling rule. The annotations refer to visible numbers on screen.
"""

import argparse
import csv
import json
from pathlib import Path

import cv2
import numpy as np

from . import study, transfer_vision
from .pilot import must
from .transfer_report import sha

STUDY = Path("runs/round2c")
TARGETS = (55, 115)
WINDOW = 30
COLUMNS = ["slot", "stage", "target_s", "elapsed_ms", "image", "sha256"]
FIELDS = ["cost", "slots", "life", "kills", "total"]
SHEET = 8


def pick(events):
    battle = next((e["t_ms"] for e in events if e["event"] == "battle"), None)
    if battle is None:
        return
    for target in TARGETS:
        frame = next(
            (
                e
                for e in events
                if e["event"] == "frame"
                and e["image"].endswith("-view.png")
                and target * 1000 <= e["t_ms"] - battle < (target + WINDOW) * 1000
            ),
            None,
        )
        if frame:
            yield dict(
                target_s=target,
                elapsed_ms=frame["t_ms"] - battle,
                image=frame["image"],
                sha256=frame["sha256"],
            )


def select(limit):
    doc = study._unlock(STUDY / "study.json")
    for slot, spec in list(doc["slots"].items())[:limit]:
        folder = STUDY / "runs" / slot
        path = folder / "events.jsonl"
        must(sha(path) == study._read(folder / "result.json")["events_sha256"], "日志不符")
        for frame in pick(study._timeline(path)):
            yield dict(slot=slot, stage=spec["stage"], **frame)


def load(row):
    f = STUDY / "runs" / row["slot"] / row["image"]
    must(sha(f) == row["sha256"], "截图摘要不符")
    im = cv2.imdecode(np.frombuffer(f.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    must(im.shape == (720, 1280, 3), "非实测分辨率")
    return im


def strip(im, label):
    output = np.full((99, 1040, 3), 249, np.uint8)
    cv2.putText(output, label, (7, 42), 0, 0.55, (77, 57, 38), 1, cv2.LINE_AA)
    output[2:82, 230:665] = im[:80, 440:875]
    output[2:96, 685:995] = im[488:582, 970:1280]
    return output


def save(path, rows, keys):
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=keys)
        writer.writeheader()
        writer.writerows(rows)


def mark(output, limit):
    rows = list(select(limit))
    output.mkdir(exist_ok=False, parents=True)
    save(output / "readings.csv", rows, COLUMNS + FIELDS)
    for start in range(0, len(rows), SHEET):
        tiles = [
            strip(load(e), f"{i + 1:02} {e['slot']} {e['target_s']}s")
            for i, e in enumerate(rows[start : start + SHEET], start)
        ]
        (output / f"hud-{start // SHEET + 1:02}.png").write_bytes(
            cv2.imencode(".png", np.vstack(tiles))[1].tobytes()
        )
    return len(rows)


def report(rows):
    results = []
    for time in (*TARGETS, "all"):
        arr = [e for e in rows if time == "all" or time == e["target_s"]]
        for field in FIELDS:
            readable = [e for e in arr if e[field] is not None]
            missing = sum(e[field + "_pred"] is None for e in readable)
            correct = sum(e[field] == e[field + "_pred"] for e in readable)
            results.append(
                dict(
                    target_s=time,
                    field=field,
                    images=len(arr),
                    readable=len(readable),
                    correct=correct,
                    missing=missing,
                    wrong=len(readable) - missing - correct,
                )
            )
    return results


def score(output):
    with (output / "readings.csv").open(encoding="utf-8-sig", newline="") as stream:
        manual = list(csv.DictReader(stream))
    rows = []
    for label, info in zip(manual, select(28), strict=True):
        must(all(label[k] == str(v) for k, v in info.items()), "标签抽样规则不符")
        data = dict(info)
        im = load(info)
        pred = transfer_vision.read_hud(im)
        for k in FIELDS:
            x = label[k]
            must(x == "NA" or (x.isdecimal() and 0 <= int(x) <= 999), "读图列只能填整数或 NA")
            data[k] = None if x == "NA" else int(x)
            data[k + "_pred"] = pred[k]
        rows.append(data)
    scores = report(rows)
    save(output / "predictions.csv", rows, list(rows[0]))
    save(output / "metrics.csv", scores, list(scores[0]))
    (output / "summary.json").write_text(json.dumps(scores, indent=2), encoding="utf-8")
    lines = [
        "# 中后段可读性复核",
        "",
        "在第二轮各局首次记录 battle 后的 [55,85) 和 [115,145) 秒内各取首张 view。"
        "使用日志经过时间，不等于倍速下的局内时间。只按文件角色和时间取样，不筛选读数好坏。"
        "缺少匹配帧时保留该采样窗口的空缺。两窗口合计最多 56 张。",
        "",
        "先制成无识别结果的原像素拼图，再由视觉助手目视读数。"
        "未另请独立人员复标。视觉上确实看不清的分母独立列出，不按算法读数反推。"
        "对目视可读者，程序拒识和读错都算未读对。该组与每局早期抽帧分栏报告。",
        "",
        "|时间窗起点|字段|有图|目视可读|读对|程序拒识|读错|",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for row in scores:
        lines.append("|" + "|".join(map(str, row.values())) + "|")
    lines += ["", "## 抽不到图的时间窗", ""]
    missing = [
        f"{slot} · {target} s"
        for slot in study._unlock(STUDY / "study.json")["slots"]
        for target in TARGETS
        if not any(r["slot"] == slot and r["target_s"] == target for r in rows)
    ]
    lines.append("、".join(missing) or "无")
    (output / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return scores[-5:]


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("mark", "score"))
    cli.add_argument("out", type=Path)
    cli.add_argument("--limit", type=int, default=28, choices=range(1, 29))
    args = cli.parse_args()
    cv2.setNumThreads(1)
    print(mark(args.out, args.limit) if args.action == "mark" else score(args.out))
