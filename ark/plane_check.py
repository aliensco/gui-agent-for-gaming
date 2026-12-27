"""One-plane perspective baseline vs the height-aware projection used on 2-4."""

import argparse
import csv
import json
import math
import statistics
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from . import round2_maps, study
from .pilot import must
from .round2_coordinates import _font
from .transfer_report import sha

# Grid intersections have half-integer coordinates because tile (0, 0) is a centre.
# Visual assistant readings from the unmapped image and 20 px ruler. The prior
# 10-centre results were already known. This is a retrospective diagnostic.
FIT = [
    (1.5, 1.5, 390, 202),
    (5.5, 1.5, 790, 202),
    (5.5, 4.5, 819, 480),
    (0.5, 4.5, 229, 480),
]
CHECK = [
    (2.5, 1.5, 489, 202),
    (4.5, 1.5, 690, 202),
    (2.5, 2.5, 482, 284),
    (3.5, 2.5, 586, 284),
    (4.5, 2.5, 693, 284),
    (0.5, 3.5, 251, 376),
    (3.5, 3.5, 584, 376),
    (4.5, 3.5, 696, 376),
    (7.5, 3.5, 1030, 376),
    (3.5, 4.5, 581, 480),
    (4.5, 4.5, 699, 480),
]
REF = "e8901041604d6f1002e026de0e55936e4d4844a9b956a3200d3775fa88401bf5"


def estimate(points):
    data = np.asarray(points, dtype=np.float32)
    must(data.shape == (4, 4) and np.isfinite(data).all(), "须有四个有效对应点")
    src, dst = [np.ascontiguousarray(part) for part in np.hsplit(data, 2)]
    must(all(cv2.isContourConvex(a) for a in (src, dst)), "交点需按凸四边形顺序排列")
    h = cv2.getPerspectiveTransform(src, dst)
    must(np.isfinite(h).all() and np.linalg.matrix_rank(h) == 3, "单应矩阵退化")
    return h


def apply(h, x, y):
    a, b, c = h @ np.array([x, y, 1.0])
    must(abs(c) > 1e-8, "点在投影无穷远")
    return float(a / c), float(b / c)


def run(out):
    source = Path("runs/round2c/runs/test-F2/008-view.png")
    must(sha(source) == REF, "参考图不一致")
    must(len({p[:2] for p in FIT + CHECK}) == len(FIT + CHECK), "控制点与验证点重合")
    h = estimate(FIT)
    rows = []
    with Image.open(source) as im:
        canvas = im.convert("RGB")
    pen = ImageDraw.Draw(canvas)
    for k, group in [("fit", FIT), ("test", CHECK)]:
        for x, y, u, v in group:
            a, b = apply(h, x, y)
            marker = "#ffdd56" if k == "fit" else "#45f5df"
            pen.ellipse((u - 10, v - 10, u + 10, v + 10), outline=marker, width=4)
            pen.line((a - 6, b, a + 6, b), width=3, fill="#ffffff")
            pen.line((a, b - 6, a, b + 6), width=3, fill="#ffffff")
            rows.append([k, x, y, u, v, a, b, math.dist((a, b), (u, v)), None])
    with Path("runs/grid-holdout/errors.csv").open(encoding="utf-8-sig", newline="") as fp:
        for r in csv.DictReader(fp):
            x, y = int(r["x"]), int(r["y"])
            high = r["high"] == "True"
            u, v = float(r["measured_x"]), float(r["measured_y"])
            a, b = apply(h, x, y)
            pred = round2_maps.center("2-4", x, y, high=high)
            must(list(pred) == [int(r["predicted_x"]), int(r["predicted_y"])], "投影已变化")
            rows.append(
                [
                    "high" if high else "ground",
                    x,
                    y,
                    u,
                    v,
                    a,
                    b,
                    math.dist((a, b), (u, v)),
                    math.dist(pred, (u, v)),
                ]
            )
    cols = [
        "role",
        "grid_x",
        "grid_y",
        "label_u",
        "label_v",
        "plane_u",
        "plane_v",
        "plane_px",
        "projection_px",
    ]
    out.mkdir(parents=True, exist_ok=False)
    with (out / "points.csv").open("x", encoding="utf-8-sig", newline="") as fp:
        w = csv.writer(fp)
        w.writerow(cols)
        w.writerows(rows)
    report = {}
    for k in ["fit", "test", "ground", "high"]:
        errors = [r[-2] for r in rows if r[0] == k]
        real = [r[-1] for r in rows if r[0] == k and r[-1] is not None]
        report[k] = dict(
            n=len(errors),
            plane_mean=round(statistics.mean(errors), 2),
            plane_max=round(max(errors), 2),
            projection_mean=round(statistics.mean(real), 2) if real else None,
        )
    must(report["ground"]["n"] == report["high"]["n"] == 5, "格心标注数异常")
    pen.rectangle((0, 0, 1280, 83), fill="#102f3c")
    for x, message, color in [
        (45, "黄圈　4 个拟合交点", "#ffdd56"),
        (460, "青圈　11 个检查点", "#45f5df"),
        (858, "白十字　单应投影", "#ffffff"),
    ]:
        pen.text((x, 19), message, font=_font(30, True), fill=color)
    canvas.save(out / "intersections.jpg", quality=90, subsampling=0)
    (out / "summary.json").write_text(
        study._json(dict(frame_sha256=REF, matrix=h.tolist(), groups=report)), encoding="utf-8"
    )
    lines = [
        "# 用四个网格交点复核平面假设",
        "",
        "2-4 的同一张 720P 普通视角中，按格心为整数、交点为半整数记坐标。视觉助手参考无预测标尺图读出四个地面交点，按凸四边形依次传给 OpenCV。另取 11 个不同交点核对误差。拟合与检查都在同一张图上，基于已有数据事后设计，不能视为独立关卡测试。",
        "",
        "|点集|点数|平面模型均值 / px|平面模型最大值 / px|实机高度投影均值 / px|",
        "|---|---:|---:|---:|---:|",
    ]
    for label, r in zip(
        ["拟合交点", "检查交点", "地面格心", "高台格心"], report.values(), strict=True
    ):
        lines.append(
            f"|{label}|{r['n']}|{r['plane_mean']:.2f}|{r['plane_max']:.2f}|{r['projection_mean'] if r['projection_mean'] is not None else '—'}|"
        )
    lines += [
        "",
        "![交点标注](intersections.jpg)",
        "",
        "地面与高台两行复用 [原十个估读格心](../grid-holdout/errors.csv)。单一平面忽略高度。实机方法使用地形、相机位姿与透视投影，拖动时另算偏转，选向后以白框验证。这里仅对普通视角做单应对照，不改变游戏动作。",
        "",
        "[逐点坐标](points.csv) · [矩阵与误差](summary.json)",
    ]
    (out / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=Path("runs/plane-check"), type=Path)
    run(parser.parse_args().out)
