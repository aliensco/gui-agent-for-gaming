"""Reproduce the formation, range and card reflow plates from one logged battle."""

import argparse
import io
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from . import field_guide, round2, round2_maps, study
from .pilot import must
from .round2_coordinates import _font
from .transfer_report import sha

ROOT = Path("runs/round2c/runs/E2-E1")
INK, TEXT, TEAL, AMBER = "#122e39", "#193a43", "#007968", "#af4c09"
PAPER, GREEN, MUTED = "#f4f8f8", "#a9e8d4", "#55717b"


def read_image(events, name):
    key = next(x["sha256"] for x in events if x["event"] == "frame" and x["image"] == name)
    path = ROOT / name
    must(key == sha(path), "样例截图摘要不符")
    return Image.open(io.BytesIO(path.read_bytes())).convert("RGB")


def heading(d, xy, text, size, fill=TEXT, strong=False, anchor="lt"):
    d.text(xy, text, fill=fill, font=_font(size, strong), anchor=anchor)


def reflow(events):
    canvas = Image.new("RGB", (1328, 586), PAPER)
    d = ImageDraw.Draw(canvas)
    facts = []
    for i, (name, who) in enumerate(
        [("008-view.png", "讯使"), ("013-view.png", "克洛丝"), ("028-view.png", "夜莺")]
    ):
        im = read_image(events, name)
        obs = next(e for e in events if e["event"] == "observation" and e["image"] == name)
        cost = obs["hud"]["cost"]
        cards = round2.cardbar(cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR), cost)
        target = next(c for c in cards if c["name"] == who)
        must(target["available"], "标记的卡片不可用")
        y = 16 + i * 190
        heading(d, (24, y), f"0{i + 1}     {who}部署前", 25, INK, True)
        heading(
            d,
            (280, y + 1),
            f"{name}     /     费用 {cost}     /     识别到 {len(cards)} 张卡",
            23,
            MUTED,
        )
        sample = next(c for c in cards if c["name"] == "夜莺")
        heading(
            d, (1300, y + 1), f"夜莺中心横坐标    {sample['center'][0]} px", 23, TEAL, True, "rt"
        )
        canvas.paste(im.crop((0, 593, 1280, 720)), (24, y + 42))
        for c in cards:
            x = c["center"][0] + 24
            if c["name"] in {who, "夜莺"}:
                color = "#62f0c3" if c["name"] == "夜莺" else "#ffbd55"
                d.rectangle((x - 47, y + 44, x + 47, y + 167), outline=color, width=5)
                d.ellipse((x - 6, y + 111, x + 6, y + 123), fill=color, outline=INK, width=1)
        facts.append(dict(image=name, cost=cost, cards=cards))
    return canvas, facts


def zone(events):
    accepted = [e for e in events if e["event"] == "receipt" and e["ok"]][:3]
    actions = [e["action"] for e in accepted]
    must([a["operator"] for a in actions] == ["讯使", "克洛丝", "夜莺"], "部署记录变化")
    medic = actions[-1]
    area = field_guide.footprint((*medic["tile"], medic["direction"]), medic["operator"])
    image = read_image(events, accepted[-1]["image"])
    canvas = Image.new("RGB", (1480, 560), PAPER)
    d = ImageDraw.Draw(canvas)
    heading(d, (24, 18), "2-2   /   E2-E1    第三次落地回执", 27, INK, True)
    heading(d, (790, 18), "夜莺向右    /    默认治疗范围", 27, INK, True)
    view = image.crop((350, 60, 1180, 590)).resize((740, 472), Image.Resampling.LANCZOS)
    canvas.paste(view, (24, 69))
    top = round2_maps.TERRAIN["2-2"]
    for row in range(1, 6):
        for col in range(4, 10):
            xy = col, row
            x, y = 792 + (col - 4) * 109, 109 + (row - 1) * 76
            t = top[row][col]
            d.rounded_rectangle(
                (x, y, x + 103, y + 70),
                6,
                fill=GREEN if xy in area else {"^": "#c3d6e0", ".": "#e4ecee"}.get(t, "#cad3d9"),
            )
            if row == 1:
                heading(d, (x + 51, y - 23), str(col), 21, MUTED, False, "mm")
            for a in actions:
                if xy == tuple(a["tile"]):
                    d.rounded_rectangle(
                        (x + 3, y + 3, x + 100, y + 67), 6, fill=TEAL if a is medic else INK
                    )
                    heading(d, (x + 51, y + 34), a["operator"], 22, "white", True, "mm")
            if col == 9:
                heading(d, (x + 119, y + 34), str(row), 20, MUTED, False, "mm")
    heading(d, (794, 509), "绿色区域为几何覆盖，实际治疗次数需另行观测。", 23, MUTED)
    for i, a in enumerate(actions):
        cx, cy = round2_maps.center("2-2", *a["tile"], high=a["operator"] in round2.HIGH)
        x = 24 + round((cx - 350) * 740 / 830)
        y = 69 + round((cy - 60) * 472 / 530)
        d.ellipse((x - 33, y - 33, x + 33, y + 33), outline="#64ffce", width=3)
        dx, dy = [(67, -80), (-120, -72), (56, 85)][i]
        d.line((x, y, x + dx, y + dy), fill="#64ffce", width=3)
        d.rounded_rectangle((x + dx - 51, y + dy - 23, x + dx + 51, y + dy + 23), 5, fill=INK)
        heading(d, (x + dx, y + dy), a["operator"], 22, "white", True, "mm")
    return canvas, dict(
        accepted=accepted,
        range=sorted(area),
        all_covered=all(tuple(a["tile"]) in area for a in actions[:-1]),
    )


def run(out):
    events = study._timeline(ROOT / "events.jsonl")
    must(
        sha(ROOT / "events.jsonl") == study._read(ROOT / "result.json")["events_sha256"],
        "样例事件变化",
    )
    cards, locs = reflow(events)
    view, evidence = zone(events)
    out.mkdir(exist_ok=False, parents=True)
    view.save(out / "healing.png")
    cards.save(out / "reflow.png")
    (out / "observations.json").write_text(
        json.dumps(dict(slot=ROOT.name, stages=locs, **evidence), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(
        [next(c["center"][0] for c in r["cards"] if c["name"] == "夜莺") for r in locs],
        evidence["all_covered"],
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, default=Path("runs/coverage"))
    run(cli.parse_args().out)
