"""Compare a line-fit fallback with existing logs, without connecting to a device."""

import csv
import json
import math
import statistics
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from . import clip_geometry, study
from .pilot import must
from .round2_coordinates import _font
from .transfer_report import sha

ROOT = Path("runs/clip-audit")
GROUPS = {"formal28": 28, "round2c": 28, "fixed6": 6, "guide9": 9, "repair3": 3, "edge3": 3, "lanes3": 3}


def samples():
    for group, count in GROUPS.items():
        root = Path("runs") / group / "runs"
        folders = sorted(root.glob("*/result.json"))
        must(len(folders) == count, "对局未完成")
        for entry in folders:
            f = entry.parent
            result = study._read(entry)
            logfile = f / "events.jsonl"
            must(result["events_sha256"] == sha(logfile), "日志已更改")
            events = study._timeline(logfile)
            frames = {e["image"]: e["sha256"] for e in events if e["event"] == "frame"}
            auth = [i for i, e in enumerate(events) if e["event"] == "authorized"]
            for i, j in zip(auth, auth[1:] + [len(events)] if auth else [], strict=True):
                start = events[i]
                part = events[i + 1 : j]
                commands = [
                    e for e in part if e["event"] == "dispatch" and e["reason"].startswith("place-")
                ]
                if not commands:
                    continue
                must(len(commands) == 1 and start["image"] == commands[0]["frame"], "截图不对应")
                selections = [
                    e["image"]
                    for e in part
                    if e["event"] == "frame" and e["image"].endswith("-selector.png")
                ]
                geos = [e["midpoint"] for e in part if e["event"] == "geometry"]
                absent = any(e["event"] == "no_placement" for e in part)
                must(len(selections) <= 1 and len(geos) <= 1, "重复选向")
                for name in [start["image"], *selections]:
                    file = study._artifact(f, name, ".png")
                    must(sha(file) == frames[name], "候选帧变更")
                    kind = (
                        "before"
                        if name == start["image"]
                        else "measured"
                        if geos
                        else "no_placement"
                        if absent
                        else "unknown"
                    )
                    yield (
                        file,
                        dict(
                            group=group,
                            slot=f.name,
                            stage=result["stage"],
                            image=name,
                            sha256=frames[name],
                            category=kind,
                            operator=start["action"]["operator"],
                            tile=start["action"]["tile"],
                            requested=commands[0]["params"][2:4],
                            logged=geos[0] if kind == "measured" else None,
                        ),
                    )


def overlay(im, row, value):
    """Draw extended edges on padding, never alter the input screenshot."""
    canvas = Image.new("RGB", (1540, 1040), "#102935")
    canvas.paste(Image.fromarray(im[:, :, ::-1]), (100, 154))
    pen = ImageDraw.Draw(canvas)
    pen.rectangle((99, 153, 1380, 874), outline="#89aab5", width=2)
    pts = [(x + 100, y + 154) for x, y in value["corners"]]
    pen.line(pts + pts[:1], fill="#5affe2", width=3)
    for x, y in pts:
        pen.ellipse((x - 9, y - 9, x + 9, y + 9), fill="#5affe2")
    u, v = value["center"]
    pen.ellipse((u + 87, v + 141, u + 113, v + 167), outline="#5affe2", width=4)
    x, y = row["requested"]
    pen.line((x + 86, y + 154, x + 114, y + 154), fill="#ffd359", width=5)
    pen.line((x + 100, y + 140, x + 100, y + 168), fill="#ffd359", width=5)
    pen.text(
        (99, 27),
        f"{row['stage']}   /   {row['slot']}    ·    {row['image']}",
        fill="white",
        font=_font(43, True),
    )
    pen.text(
        (99, 91),
        f"青线为四边拟合，圆心为角点均值，黄十字为请求落点。两点相距 {row['offset_px']:.2f} px。",
        fill="#b7e0dc",
        font=_font(32),
    )
    return canvas


def audit():
    cv2.setNumThreads(1)
    rows, examples = [], {}
    for file, row in samples():
        image = cv2.imdecode(np.frombuffer(file.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        value = clip_geometry.estimate(image)
        row.update(
            recovered=bool(value),
            center=None,
            clipped=None,
            support=None,
            offset_px=None,
            difference_px=None,
        )
        if value:
            mid = value["center"]
            row.update(
                center=mid,
                clipped=value["clipped"],
                support=value["support"],
                offset_px=round(math.dist(mid, row["requested"]), 3),
            )
            if row["logged"]:
                row["difference_px"] = round(math.dist(mid, row["logged"]), 3)
            elif row["category"] == "unknown" and row["group"] == "round2c":
                examples[row["slot"]] = overlay(image, row, value)
        rows.append(row)
    ROOT.mkdir(exist_ok=False)
    with (ROOT / "measurements.csv").open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    for slot, example in examples.items():
        example.save(ROOT / (slot + ".jpg"), quality=91, subsampling=0)
    summary = {}
    for k in ["before", "no_placement", "measured", "unknown"]:
        selected = [r for r in rows if r["category"] == k]
        hits = [r for r in selected if r["recovered"]]
        errors = [r["difference_px"] for r in hits if r["difference_px"] is not None]
        summary[k] = dict(
            n=len(selected),
            distinct=len({r["sha256"] for r in selected}),
            fit=len(hits),
            within=sum(r["offset_px"] <= 32 for r in hits),
            median_delta=round(statistics.median(errors), 3) if errors else None,
        )
    (ROOT / "summary.json").write_text(study._json(summary), encoding="utf-8")
    lines = [
        "# 画面边缘选向框离线复核",
        "",
        "对七组全部实际放置命令，按日志抽取执行前与首次选向截图。白线先经概率霍夫变换，再对附近像素作稳健直线拟合。要求两组斜率、四个交点、凸包及中空区域一致，每条边至少 84/180 采样点可见，可见段至少 93% 有白线支持。两个候选相距过远时拒识。拟合阶段不读取请求点。",
        "",
        "|原记录|帧|不同图片|可拟合|距请求点不超过 32 px|对原框中心偏差中位数 / px|",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for code, title in zip(
        summary, ["执行前负例", "原判未放下", "原有几何记录", "原未测量"], strict=True
    ):
        r = summary[code]
        lines.append(
            f"|{title}|{r['n']}|{r['distinct']}|{r['fit']}|{r['within']}|{r['median_delta'] if r['median_delta'] is not None else '—'}|"
        )
    lines += [
        "",
        "## 原先未测量的帧",
        "",
        "|组别与局号|截图|干员|推算中心|距原请求 / px|",
        "|---|---|---|---|---:|",
    ]
    for r in rows:
        if r["category"] == "unknown":
            lines.append(
                f"|{r['group']} / {r['slot']}|{r['image']}|{r['operator']}|{r['center'] or '拒识'}|{r['offset_px'] if r['recovered'] else '—'}|"
            )
    lines += [
        "",
        "这是看过 2-4 下沿及 3-1 右沿样本之后的工程诊断，同一格可能重复出现。原日志类别是参照，缺少独立逐像素真值。偏差小只说明构图相容，无法确认当时能否完成部署。edge3 另行登记，只有该组三局中的第七步在原方法失败时允许追加检测，需通过更严格的 12 px、98% 白线支撑及选向界面复核。该组自身的拟合中心不能视为独立参照，不重判任何早期的中断和输赢。",
        "",
        "[逐次测量](measurements.csv)　" + "　".join(f"[{s}]({s}.jpg)" for s in examples),
    ]
    (ROOT / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    audit()
