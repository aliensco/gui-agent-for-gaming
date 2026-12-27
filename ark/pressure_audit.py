"""Evaluate the post-hoc caster warning and replay the allied HP-strip gate on 2-4."""

import argparse
import csv
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from . import pressure, round2, study
from .pilot import must
from .round2_coordinates import _font
from .transfer_report import sha

ROOT = Path("runs/pressure-audit")
COHORTS = ("round2c", "fixed6", "guide9", "repair3")
TIMES = (0, 12, 35, 90)
TILE = [2, 1]
BLACK, TEAL, MUTED = "#12303d", "#006b62", "#395966"


def records():
    for cohort in COHORTS:
        base = Path("runs") / cohort
        for slot, spec in study._unlock(base / "study.json")["slots"].items():
            if spec["stage"] != "2-4":
                continue
            f = base / "runs" / slot
            path = f / "events.jsonl"
            must(sha(path) == study._read(f / "result.json")["events_sha256"], "日志校验失败")
            yield f, study._timeline(path)


def points():
    for f, events in records():
        if f == pressure.REF:
            continue  # all of the template episode is excluded
        battle = next((e["t_ms"] for e in events if e["event"] == "battle"), None)
        if battle is None:
            continue
        for sec, end in zip(TIMES, (12, 35, 55, 115), strict=True):
            e = next(
                (
                    e
                    for e in events
                    if e["event"] == "frame"
                    and e["image"].endswith("-view.png")
                    and sec * 1000 <= e["t_ms"] - battle < end * 1000
                ),
                None,
            )
            if e is not None:
                must(sha(f / e["image"]) == e["sha256"], "定位图有误")
                yield (
                    f,
                    dict(
                        cohort=f.parent.parent.name,
                        slot=f.name,
                        start_s=sec,
                        elapsed_ms=e["t_ms"] - battle,
                        image=e["image"],
                        sha256=e["sha256"],
                    ),
                )


def table(name, rows):
    if not rows:
        return
    with (ROOT / name).open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def mark():
    ROOT.mkdir(parents=True, exist_ok=False)
    docs, tiles = [], []
    for i, (f, p) in enumerate(points()):
        docs.append(dict(**p, present=""))
        image = round2.load(f / p["image"])
        tile = np.full((170, 180, 3), 243, np.uint8)
        tile[2:144, 4:176] = image[64:206, 351:523]
        cv2.putText(
            tile,
            f"{i + 1:02}   {p['slot']}  {p['start_s']}s",
            (6, 161),
            0,
            0.4,
            (55, 43, 20),
            1,
            cv2.LINE_AA,
        )
        tiles.append(tile)
    table("labels.csv", docs)
    for n in range(0, len(tiles), 24):
        chosen = tiles[n : n + 24]
        chosen.extend([np.full_like(tiles[0], 245)] * (-len(chosen) % 6))
        (ROOT / f"sheet-{n // 24 + 1}.png").write_bytes(
            cv2.imencode(
                ".png", np.vstack([np.hstack(chosen[j : j + 6]) for j in range(0, len(chosen), 6)])
            )[1].tobytes()
        )
    return len(tiles)


def exchanges(f, events):
    """Only consider the normal executor's ambiguous condition, never alter the old record."""
    frames = {e["image"]: e["sha256"] for e in events if e["event"] == "frame"}
    accepted = []
    pre = last = None
    for e in events:
        if e["event"] == "authorized":
            pre = e["image"]
            last = None
        if e["event"] != "receipt":
            continue
        if (
            e["absent"]
            and e["located"]
            and e["before"]["slots"] == e["after"]["slots"]
            and accepted
            and pre
        ):
            for file in (pre, e["image"]):
                must(sha(f / file) == frames[file], "回执图不匹配")
            a, b = round2.load(f / pre), round2.load(f / e["image"])
            current = pressure.exchange("2-4", accepted, a, b) if round2.practice(b) else {}
            proposal = current.get("exchange", {}).get("departed")
            yield dict(
                cohort=f.parent.parent.name,
                slot=f.name,
                pre=pre,
                frame=e["image"],
                target=e["action"]["operator"],
                red_change=pressure.red_area(b) - pressure.red_area(a),
                departed=proposal["operator"] if proposal else "",
                old_pre_bar=round2.maps.locate(
                    "2-4", a, proposal["tile"], proposal["operator"] in round2.HIGH
                )
                if proposal
                else None,
                consecutive=bool(current and current == last),
                recorded_ok=e["ok"],
            )
            last = current
        else:
            last = None
        if e["ok"]:
            accepted.append(e["action"])


def figure():
    canvas = Image.new("RGB", (1494, 598), "#f1f6f6")
    d = ImageDraw.Draw(canvas)
    for n, (file, title) in enumerate(
        [
            ("013-view.png", "01   远程威胁进入上方通路"),
            ("028-view.png", "02   克洛丝残血，蓝条缩短"),
            ("031-feedback.png", "03   夜莺到位，克洛丝进入冷却"),
        ]
    ):
        im = round2.load(pressure.REF / file)
        x = 24 + n * 490
        vis = Image.fromarray(cv2.cvtColor(im, cv2.COLOR_BGR2RGB))
        d.text((x, 16), title, font=_font(25, True), fill=BLACK)
        crop = (179, 74, 649, 520)
        canvas.paste(vis.crop(crop), (x, 68))
        for e in pressure.threats(im, "2-4"):
            u, v, w, h = e["box"]
            u, v = x + u - crop[0], 68 + v - crop[1]
            d.rectangle((u - 2, v - 2, u + w + 2, v + h + 2), outline="#ffb44b", width=4)
        for point in ((2, 3), (2, 4)):
            bar = pressure.strip(im, "2-4", point, True)
            if bar is not None:
                u, v = x + bar["x"] - crop[0], 68 + bar["y"] - crop[1]
                d.rectangle(
                    (u - 4, v - 5, u + bar["w"] + 4, v + bar["h"] + 4), outline="#32ffd2", width=3
                )
        if n == 2:
            canvas.paste(vis.crop((0, 609, 172, 720)), (x + 296, 399))
            d.rectangle((x + 296, 399, x + 468, 510), outline="#ffb44b", width=3)
        hud = round2.read_hud(im)
        d.text((x, 528), file, font=_font(21, True), fill=TEAL)
        d.text(
            (x + 210, 528),
            f"费用 {hud['cost']}   /   余位 {hud['slots']}",
            font=_font(21),
            fill=MUTED,
        )
    d.text(
        (24, 566),
        "test-F2    /    橙框标出模板匹配区域和冷却栏局部，绿框标出血条。此图用于复盘，未改写原始回执。",
        font=_font(19),
        fill=MUTED,
    )
    canvas.save(ROOT / "incident.png")


def score():
    with (ROOT / "labels.csv").open(encoding="utf-8-sig", newline="") as stream:
        labels = list(csv.DictReader(stream))
    rows = []
    for (f, p), label in zip(points(), labels, strict=True):
        must(all(str(v) == label[k] for k, v in p.items()), "采样身份不符")
        v = label["present"]
        must(v in {"0", "1", "NA"}, "缺少目视读数")
        threats = pressure.threats(round2.load(f / p["image"]), "2-4")
        match = next((t for t in threats if t["tile"] == TILE), None)
        rows.append(
            dict(
                **p,
                present=v,
                detected=int(bool(match)),
                similarity=match["similarity"] if match else None,
            )
        )
    swaps = [s for f, events in records() for s in exchanges(f, events)]
    table("predictions.csv", rows)
    table("exchange-frames.csv", swaps)
    figure()
    metrics = {}
    for name in ("all", *COHORTS):
        subset = [r for r in rows if name == "all" or name == r["cohort"]]
        c = {k: 0 for k in ("tp", "fp", "fn", "tn", "unreadable")}
        for r in subset:
            if r["present"] == "NA":
                c["unreadable"] += 1
            else:
                c[("tn", "fp", "fn", "tp")[2 * int(r["present"]) + r["detected"]]] += 1
        metrics[name] = c
    (ROOT / "summary.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    md = [
        "# 2-4 的局部威胁与低血量复核",
        "",
        "目标是判断 (2,1) 这一格附近是否能看见深色兜帽、红色饰带的远程敌人。"
        "排除整局模板来源 test-F2。其余十四局在进入战场后的 [0,12)、[12,35)、[35,55)、[90,115) 秒各取第一张 view。"
        "未取得画面的窗口不补抽。取固定原图局部由视觉助手读图，缺少独立人工复标。"
        "整图匹配的预测须落在目标格才计为检出。同关不同局存在高度相似帧。",
        "",
        "|组别|正确检出|误报|漏检|正确排除|无法判读|",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name, c in metrics.items():
        md.append("|" + name + "|" + "|".join(map(str, c.values())) + "|")
    md += [
        "",
        "两种姿态模板均取自 test-F2，只定位这一类已见敌人。2.5 格是发出警示的工程阈值，"
        "没有测量真实攻击半径。若未识别到该目标，不推断全图安全。",
        "",
        "exchange-frames.csv 重放卡面消失、目标蓝条可见、余位不变的疑难回执。"
        "新方法以蓝条的左端定位短血条，并继续要求新增冷却色块、恰好一名已知干员消失、"
        "两帧观察一致。consecutive 表示此帧与上一帧证据一致，不能按行累加为落地人数。"
        "前期记录只做诊断，原始确认数与胜负不变。",
    ]
    (ROOT / "README.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return metrics


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("step", choices=("mark", "score"))
    opt = cli.parse_args()
    cv2.setNumThreads(1)
    print(mark() if opt.step == "mark" else score())
