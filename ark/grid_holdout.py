"""Independent coordinate reading on the first observation of the unseen 2-4 stage.

The mark command produces a pixel ruler only. No projected center is displayed.
Labels are visual readings of top faces, not inferred from the camera projection.
"""

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path

import cv2
import numpy as np

from . import round2_maps as maps
from . import study
from .pilot import must

ROOT = Path("runs/round2c")
SLOT = "test-F2"
STAGE = "2-4"
SITES = [(2, 2), (4, 2), (6, 2), (1, 4), (4, 5), (3, 1), (2, 3), (5, 3), (6, 4), (3, 5)]
COLUMNS = ["x", "y", "left", "right", "cy", "frame_sha256"]


def source():
    folder = ROOT / "runs" / SLOT
    entries = study._timeline(folder / "events.jsonl")
    first = next(
        e for e in entries if e.get("event") == "frame" and e["image"].endswith("-view.png")
    )
    must(study._read(folder / "ticket.json")["stage"] == STAGE, "留出关卡不同")
    data = (folder / first["image"]).read_bytes()
    must(hashlib.sha256(data).hexdigest() == first["sha256"], "输入帧不匹配")
    im = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    must(im.shape == (720, 1280, 3), "需要原始 720p 截图")
    return first, im


def ruler(im):
    grid = im.copy()
    for x in range(0, 1280, 20):
        cv2.line(grid, (x, 0), (x, 719), (254, 254, 254), 1 if x % 100 else 2)
    for y in range(0, 720, 20):
        cv2.line(grid, (0, y), (1279, y), (254, 254, 254), 1 if y % 100 else 2)
    ret = cv2.addWeighted(grid, 0.28, im, 0.72, 0)
    for x in range(100, 1280, 100):
        for y in (38, 348, 678):
            cv2.putText(ret, str(x), (x, y), 0, 0.48, (15, 245, 255), 1, cv2.LINE_AA)
    for y in range(100, 720, 100):
        for x in (4, 1230):
            cv2.putText(ret, str(y), (x, y), 0, 0.5, (15, 245, 255), 1, cv2.LINE_AA)
    return ret


def measure(rows, digest):
    must(len(rows) == len(SITES) == 10, "十个点均须保留")
    out = []
    for xy, values in zip(SITES, rows, strict=True):
        x, y = xy
        high = len(out) >= 5
        must(
            list(values) == COLUMNS
            and maps.TERRAIN[STAGE][y][x] == ("^" if high else ".")
            and (int(values["x"]), int(values["y"])) == xy
            and values["frame_sha256"] == digest,
            "测点、地形或输入摘要不匹配",
        )
        result = dict(x=x, y=y, high=high)
        if values["cy"] == "NA":
            must(values["left"] == values["right"] == "NA", "缺测需三列均为 NA")
            out.append(dict(**result, within=False, error_px=None))
            continue
        left, right, cy = [int(values[k]) for k in ("left", "right", "cy")]
        must(0 <= left < right < 1280 and 0 <= cy < 720, "标注越界")
        cx = (left + right) / 2
        u, v = maps.center(STAGE, x, y, high=high)
        dist = math.hypot(u - cx, v - cy)
        out.append(
            dict(
                **result,
                measured_x=cx,
                measured_y=cy,
                predicted_x=u,
                predicted_y=v,
                observed_width=right - left,
                error_px=round(dist, 2),
                error_cell_width=round(dist / (right - left), 4),
                within=dist < (right - left) / 4,
            )
        )
    return out


def draw(im, rows):
    canvas = im.copy()
    for e in rows:
        if e["error_px"] is None:
            continue
        pos = round(e["measured_x"]), e["measured_y"]
        dest = e["predicted_x"], e["predicted_y"]
        cv2.circle(canvas, pos, round(e["observed_width"] / 4), (50, 180, 90), 2)
        cv2.drawMarker(canvas, pos, (0, 224, 255), cv2.MARKER_CROSS, 22, 3)
        cv2.drawMarker(canvas, dest, (255, 220, 30), cv2.MARKER_TILTED_CROSS, 16, 2)
        text = f"({e['x']},{e['y']})"
        for c, t in (((0, 0, 0), 3), ((245, 245, 245), 1)):
            cv2.putText(canvas, text, (pos[0] - 22, pos[1] - 13), 0, 0.49, c, t, cv2.LINE_AA)
    return canvas


def write_csv(path, columns, rows):
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def run(out, mark):
    first, im = source()
    out.mkdir(exist_ok=True, parents=True)
    file = out / "points.csv"
    if mark:
        write_csv(file, COLUMNS, [dict(x=x, y=y, frame_sha256=first["sha256"]) for x, y in SITES])
        (out / "ruler.png").write_bytes(cv2.imencode(".png", ruler(im))[1].tobytes())
        return first["image"]
    with file.open(encoding="utf-8-sig", newline="") as f:
        rows = measure(list(csv.DictReader(f)), first["sha256"])
    write_csv(out / "errors.csv", list(dict.fromkeys(k for row in rows for k in row)), rows)
    (out / "comparison.png").write_bytes(cv2.imencode(".png", draw(im, rows))[1].tobytes())
    summary = dict(
        stage=STAGE,
        slot=SLOT,
        frame=first["image"],
        sha256=first["sha256"],
        points=len(rows),
        passed=sum(r["within"] for r in rows),
        missing=sum(r["error_px"] is None for r in rows),
        ground=sum(r["within"] and not r["high"] for r in rows),
        high=sum(r["within"] and r["high"] for r in rows),
    )
    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out / "README.md").write_text(
        "# 2-4 首帧格心检查\n\n"
        "在首次进入第二轮留出关前按静态地形选定五个地面格和五个高台格。"
        "固定取 test-F2 的首张 view，全屏像素坐标从左上起算。"
        "用未画预测点的 20 像素标尺图，由视觉助手按格顶面中线读左右边界和纵向中心。"
        "横坐标为左右平均值。看不清的三列填 NA，按未通过计。"
        "这是一次视觉估读，没有第二名独立标注者。\n\n"
        "绿色圆半径为读图格宽的四分之一，黄色加号为读图中心，青色叉为相机投影。"
        "欧氏距离严格小于半径才通过。普通视角只检验屏幕与地形的配准，"
        "另用选向框和落地回执检验实际操作。\n",
        encoding="utf-8",
    )
    return summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    cli.add_argument("--mark", action="store_true")
    args = cli.parse_args()
    print(run(args.out, args.mark))
