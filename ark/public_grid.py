"""Reproduce a manual, single-plane SV-7 geometry check on two public PNGs."""

import csv
import hashlib
import html
import json
import math
import os
from pathlib import Path
from statistics import fmean
from urllib.parse import quote

import cv2
import numpy as np

from vision.geometry import _fit, _project

INPUTS = Path("runs/ark-hud/inputs")
OUTPUT = Path("runs/ark-grid")
SIZE = (2340, 1080)
GRID = (10, 5)  # Local bounding box only. No information on deployable tiles.
HASHES = {
    "sv-early.png": "5e3a5c5feacb0d7d5f1cd7056d3de034a03f46d79585aa8f256aaced21fcab4c",
    "sv-late.png": "549126d95bd38e0862550301c077fec527ce712c9419cceb4fbb85ece8187b53",
}

# Hand-selected ground-level intersections [local u, local v, original x, original y].
# The second frame has different grid sites, not repeat labels for the fit points.
EARLY = (
    (0, 1, 584, 290),
    (4, 1, 1053, 290),
    (5, 1, 1170, 290),
    (0, 2, 563, 387),
    (5, 2, 1170, 387),
    (8, 4, 1572, 605),
    (0, 5, 468, 730),
    (2, 5, 748, 730),
    (9, 5, 1732, 730),
)
LATE = (
    (5, 3, 1170, 491),
    (6, 3, 1298, 491),
    (7, 4, 1439, 605),
    (6, 5, 1311, 730),
    (7, 5, 1451, 730),
    (8, 5, 1591, 730),
)


def _verify(path, expected):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"{path.name} 与人工标注对应的 PNG 指纹不符")
    im = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    if im is None or im.shape[:2][::-1] != SIZE:
        raise ValueError(f"{path.name} 不是 2340×1080 原尺寸图")


def _measure(matrix, points):
    rows = []
    for u, v, x, y in points:
        if not (0 <= u <= GRID[0] and 0 <= v <= GRID[1] and 0 <= x < SIZE[0] and 0 <= y < SIZE[1]):
            raise ValueError("坐标越界")
        pred = _project(matrix, (u, v))
        step = 1 if u + 1 <= GRID[0] else -1
        width = math.dist(pred, _project(matrix, (u + step, v)))
        err = math.dist(pred, (x, y))
        rows.append(
            dict(
                u=u,
                v=v,
                x=x,
                y=y,
                pred_x=pred[0],
                pred_y=pred[1],
                width_px=width,
                error_px=err,
                error_cells=err / width,
            )
        )
    return {
        "n": len(rows),
        "mean_px": fmean(r["error_px"] for r in rows),
        "max_px": max(r["error_px"] for r in rows),
        "mean_cells": fmean(r["error_cells"] for r in rows),
        "max_cells": max(r["error_cells"] for r in rows),
        "points": rows,
    }


def evaluate(early=EARLY, late=LATE):
    """Fit the first frame only, then use the frozen matrix on unseen intersections."""
    if len(early) < 6 or len(late) < 3:
        raise ValueError("至少需要 6 个控制点和 3 个留出点")
    both = [*early, *late]
    if len({(u, v) for u, v, _, _ in both}) != len(both):
        raise ValueError("控制与留出点的局部坐标不得重复")
    matrix, _ = _fit(list(early), GRID, SIZE)
    return {
        "scope": "SV-7 manual ground intersections, local grid, fixed battle camera",
        "size": SIZE,
        "grid": GRID,
        "matrix": matrix.tolist(),
        "fit": _measure(matrix, early),
        "holdout": _measure(matrix, late),
    }


def _panel(title, stats, path, out):
    src = html.escape(quote(Path(os.path.relpath(path, out)).as_posix()))
    marks, table = [], []
    for i, row in enumerate(stats["points"], 1):
        x, y = row["x"], row["y"]
        px, py = row["pred_x"], row["pred_y"]
        marks.append(
            f'<circle cx="{x}" cy="{y}" r="12" fill="none" stroke="#50ffec" stroke-width="3"/>'
            f'<path d="M{x - 8} {y}h16 M{x} {y - 8}v16" stroke="#50ffec" stroke-width="1.5"/>'
            f'<circle cx="{px}" cy="{py}" r="1.6" fill="#ff4568"/>'
            f'<text x="{x + 14}" y="{y - 14}" stroke="#10191f" stroke-width="5" '
            f'paint-order="stroke" font-size="28" fill="white">{i}</text>'
        )
        table.append(
            f"<tr><td>{i}</td><td>{row['u']}, {row['v']}</td><td>{x}, {y}</td>"
            f"<td>{px:.3f}, {py:.3f}</td><td>{row['width_px']:.3f}</td>"
            f"<td>{row['error_px']:.3f}</td><td>{row['error_cells']:.6f}</td></tr>"
        )
    return f"""
    <h2>{title} · {stats["n"]} 个交点</h2>
    <p>平均 {stats["mean_px"]:.3f} px（{stats["mean_cells"]:.6f} 格宽）　
    最大 {stats["max_px"]:.3f} px（{stats["max_cells"]:.6f} 格宽）</p>
    <div><svg viewBox="0 0 2340 1080" role="img" aria-label="{title}">
    <image href="{src}" width="2340" height="1080"/>{"".join(marks)}</svg></div>
    <div><table><thead><tr><th>序号</th><th>局部 u, v</th><th>人工 x, y</th>
    <th>预测 x, y</th><th>格宽 px</th><th>误差 px</th><th>误差 / 格宽</th></tr></thead>
    <tbody>{"".join(table)}</tbody></table></div>"""


def run(inputs=INPUTS, out=OUTPUT):
    for filename, digest in HASHES.items():
        _verify(inputs / filename, digest)
    report = evaluate()
    report["sha256"] = HASHES
    out.mkdir(parents=True, exist_ok=True)
    panels = []
    with (out / "points.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=["source", "split", *report["fit"]["points"][0]])
        writer.writeheader()
        for split, title, source in (
            ("fit", "早帧 4/29 · 拟合", "sv-early.png"),
            ("holdout", "晚帧 20/29 · 留出检验", "sv-late.png"),
        ):
            stats = report[split]
            for row in stats["points"]:
                writer.writerow(dict(source=source, split=split, **row))
            panels.append(_panel(title, stats, inputs / source, out))
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    page = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>SV-7 地面坐标复核</title><style>
    body{max-width:1120px;margin:30px auto;padding:0 18px;font:16px/1.65 system-ui;
    background:#0c1720;color:#e6eef6} h2{margin-top:2em;color:#62e1d1} div{overflow:auto}
    svg,table{width:100%}table{font-variant-numeric:tabular-nums;white-space:nowrap}
    th,td{text-align:right;padding:6px;border-bottom:1px solid #294656}
    a{color:#86ceff}input:checked~div svg{width:2340px}label{cursor:pointer}</style>
    <h1>SV-7 · 地面坐标复核</h1>
    <p>早帧拟合，晚帧用不同交点检验。两帧同关、同视角，均为人工选点。
    误差以原图像素和预测的同排一格宽度表示。结果仅适用于局部地面，不能证明自动定位或部署成功。</p>
    <p>青色十字为人工标注，红点为预测。可放大浏览器核对格缝。
    <a href="points.csv">逐点 CSV</a>　<a href="report.json">矩阵与指标 JSON</a></p>
    <input type="checkbox" id="zoom"><label for="zoom">原始尺寸查看（横向滚动）</label>
    """
    (out / "index.html").write_text(page + "".join(panels) + "</html>", encoding="utf-8")
    return report


if __name__ == "__main__":
    result = run()["holdout"]
    print(
        f"SV-7 n={result['n']}  mean={result['mean_px']:.6f} px / {result['mean_cells']:.6f} cells"
        f"  max={result['max_px']:.6f} px / {result['max_cells']:.6f} cells  {OUTPUT / 'index.html'}"
    )
