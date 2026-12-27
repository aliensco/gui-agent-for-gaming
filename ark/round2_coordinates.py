"""从已封存实机日志和选向原图复算两轮坐标投影。无设备、网络或模型调用。"""

import argparse
import csv
import json
import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import pilot, round2_maps, study, transfer_map
from .edge_face import edge_face
from .round2_face import safe_face
from .study import _artifact, _check, _json, _read, _timeline
from .transfer_report import sha

ROUNDS = ("formal28", "round2c")
LIMIT = 32


def projection(name, stage, action):
    high = action["operator"] in (
        pilot.HIGH if name == "formal28" else pilot.HIGH | {"克洛丝", "炎熔"}
    )
    center = transfer_map.center if name == "formal28" else round2_maps.center
    return dict(
        high=high,
        normal_px=list(center(stage, *action["tile"], high=high)),
        projected_px=list(center(stage, *action["tile"], side=True, high=high)),
    )


def _pixel_geometry(name, im, requested):
    methods = [pilot.face_geometry]
    if name == "round2c":
        methods.append(safe_face)
    for fn in [*methods, edge_face]:
        try:
            return fn.__name__, fn(im, requested)
        except ValueError:
            continue
    return "none", None


def _measure(geometry, requested):
    corners = np.asarray(geometry["corners"], dtype=float)
    _check(corners.shape == (4, 2) and np.isfinite(corners).all(), "选向角点无效")
    middle = corners.mean(axis=0)
    offset = math.dist(middle, requested)
    _check(
        geometry["requested"] == requested
        and geometry["midpoint"] == middle.tolist()
        and round(offset, 3) == geometry["offset_px"]
        and geometry["limit_px"] == LIMIT
        and geometry["aligned"] is (offset <= LIMIT),
        "选向几何记录与角点复算不符",
    )
    return dict(
        corners=geometry["corners"],
        center_px=middle.tolist(),
        dx_px=float(middle[0] - requested[0]),
        dy_px=float(middle[1] - requested[1]),
        offset_px=offset,
        within_32=offset <= LIMIT,
        clipped=bool(((corners < 0) | (corners >= [1280, 720])).any()),
    )


def _decode(folder, filename):
    im = cv2.imdecode(
        np.frombuffer(_artifact(folder, filename, ".png").read_bytes(), np.uint8), cv2.IMREAD_COLOR
    )
    _check(im is not None and im.shape == (720, 1280, 3), "选向图尺寸异常")
    return im


def slot_rows(name, folder, slot, stage, events):
    """以原始放置授权为单元，保留无框、未放下、偏格和回执未确认的事件。"""
    frames = {e["image"]: e for e in events if e["event"] == "frame"}
    checked = set()

    def verify(fn):
        if fn not in checked:
            _check(
                Path(fn).name == fn and sha(_artifact(folder, fn, ".png")) == frames[fn]["sha256"],
                "截图摘要不符 " + fn,
            )
            checked.add(fn)
        return frames[fn]

    rows = []
    indices = [i for i, e in enumerate(events) if e["event"] == "authorized"]
    for i, j in zip(indices, (indices + [len(events)])[1:], strict=True):
        auth = events[i]
        action = auth["action"]
        verify(auth["image"])
        section = events[i + 1 : j]
        placed = [
            e for e in section if e["event"] == "dispatch" and e["reason"].startswith("place-")
        ]
        choices = [
            e for e in section if e["event"] == "frame" and e["image"].endswith("-selector.png")
        ]
        _check(len(placed) <= 1 and len(choices) <= len(placed), "授权与放置或选向帧不匹配")
        requested = None
        if placed:
            cmd = placed[0]
            _check(
                cmd["kind"] == "swipe"
                and cmd["frame"] == auth["image"]
                and cmd["reason"] == "place-" + action["operator"],
                "放置与授权动作不一致",
            )
            requested = cmd["params"][2:4]
        row = dict(
            round=name,
            slot=slot,
            stage=stage,
            frame_id=action["frame_id"],
            operator=action["operator"],
            tile=action["tile"],
            direction=action["direction"],
            authorized=auth["image"],
            **projection(name, stage, action),
            requested_px=requested,
            selector=None,
            selector_sha256=None,
            geometry_source=None,
            corners=None,
            center_px=None,
            dx_px=None,
            dy_px=None,
            offset_px=None,
            within_32=None,
            clipped=None,
            recheck=None,
            retry_frame=None,
            feedback_frames=[],
            receipt=None,
            confirmed=False,
            status="no_selector",
        )
        rows.append(row)
        if not choices:
            continue
        selector = choices[0]
        _check(cmd["t_ms"] <= selector["t_ms"], "选向早于放置")
        image = selector["image"]
        row.update(selector=image, selector_sha256=verify(image)["sha256"])
        geometry = [e for e in section if e["event"] == "geometry"]
        _check(len(geometry) <= 1, "同一次放置有多个初始选向框")
        method, detected = _pixel_geometry(name, _decode(folder, image), requested)
        row["geometry_source"] = method
        if geometry:
            g = geometry[0]
            _check(g["t_ms"] >= selector["t_ms"], "选向几何时间错误")
            row.update(_measure(g, requested))
            row["recheck"] = detected is not None and detected["corners"] == g["corners"]
            row["status"] = "within_32" if row["within_32"] else "over_32"
        else:
            row["status"] = (
                "no_placement"
                if any(e["event"] == "no_placement" for e in section)
                else "unmeasured"
            )
        for e in section:
            if e["event"] not in {"direction_retry", "receipt"}:
                continue
            _check(e["action"] == action and e["t_ms"] >= selector["t_ms"], "反馈与原动作不一致")
            verify(e["image"])
            if e["event"] == "direction_retry":
                _check(
                    not row["retry_frame"]
                    and e["image"].endswith("-retry.png")
                    and row["feedback_frames"],
                    "补发证据错误",
                )
                row["retry_frame"] = e["image"]
            else:
                row["feedback_frames"].append(e["image"])
                if e["ok"]:
                    _check(e["located"] and e["absent"] and not row["confirmed"], "回执证据错误")
                    row.update(confirmed=True, receipt=e["image"])
    total = sum(e["event"] == "frame" and e["image"].endswith("-selector.png") for e in events)
    _check(total == sum(r["selector"] is not None for r in rows), "存在无法关联的选向帧")
    return rows


def summary(rows):
    frames = [r for r in rows if r["selector"]]
    measured = [r for r in frames if r["offset_px"] is not None]
    values = [r["offset_px"] for r in measured]
    n, m = len(frames), len(measured)
    good = sum(r["within_32"] for r in measured)

    def ratio(x, y):
        return round(x / y, 6) if y else None

    def quantile(q):
        return round(float(np.quantile(values, q, method="linear")), 4) if values else None

    return dict(
        authorized=len(rows),
        selectors=n,
        no_selector=len(rows) - n,
        measured=m,
        clipped=sum(r["clipped"] for r in measured),
        coverage=ratio(m, n),
        unmeasured=n - m,
        no_placement=sum(r["status"] == "no_placement" for r in frames),
        within_32=good,
        over_32=m - good,
        conditional=ratio(good, m),
        all_selectors=ratio(good, n),
        median_px=quantile(0.5),
        p95_px=quantile(0.95),
        max_px=quantile(1),
        projected_match=sum(r["projected_px"] == r["requested_px"] for r in frames),
        reproduced=sum(r["recheck"] for r in measured),
        retried=sum(bool(r["retry_frame"]) for r in frames),
        confirmed=sum(r["confirmed"] for r in frames),
    )


def read_round(root, name):
    path = root / "runs" / name
    doc = study._unlock(path / "study.json")
    _check(doc.get("backend") == "adb" and len(doc["slots"]) == 28, "不是登记的 ADB 计划")
    missing = []
    rows = []
    for slot, spec in doc["slots"].items():
        folder = path / "runs" / slot
        if not (folder / "result.json").is_file():
            missing.append(slot)
            continue
        _check(
            folder.resolve() == (path / "runs").resolve() / slot and Path(slot).name == slot,
            "槽位路径无效",
        )
        result = _read(_artifact(folder, "result.json"))
        events_path = _artifact(folder, "events.jsonl")
        events = _timeline(events_path)
        _check(
            result["events_sha256"] == sha(events_path)
            and events[0]["event"] == "setup"
            and events[-1]["event"] == "end"
            and result["slot"] == events[0]["slot"] == slot
            and result["stage"] == events[0]["stage"] == spec["stage"]
            and events[0]["mode"] == result["mode"] == "ark-adb"
            and _read(_artifact(folder, "ticket.json"))["slot"] == slot,
            "局号、关卡或事件摘要不符",
        )
        part = slot_rows(name, folder, slot, spec["stage"], events)
        _check(
            sum(r["confirmed"] for r in part) == result["confirmed"]
            and sum(r["requested_px"] is not None for r in part) == result["actions"],
            "动作统计与实测结果不符",
        )
        rows.extend(part)
    return dict(
        round=name,
        closed=28 - len(missing),
        missing=missing,
        stats=summary(rows),
        rows=rows,
        example=None,
    )


def _font(size, bold=False):
    names = (
        ["msyhbd.ttc", "NotoSansCJK-Bold.ttc", "DejaVuSans-Bold.ttf"]
        if bold
        else ["msyh.ttc", "NotoSansCJK-Regular.ttc", "DejaVuSans.ttf"]
    )
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default(size)


def overlay(im, row, out):
    """地图局部与同一原图的中心放大。两幅均为截图像素复核，不重绘游戏。"""
    canvas = Image.new("RGB", (1560, 870), "#0b1727")
    draw = ImageDraw.Draw(canvas)
    teal, orange, blue, white = "#42ecd0", "#ffac46", "#78bcff", "#f2f7ff"
    muted = "#adc4da"
    chinese = (
        "DejaVu" not in _font(16).getname()[0] and "default" not in _font(16).getname()[0].lower()
    )

    def text(x, y, cn, en, size, color=white, bold=False):
        draw.text((x, y), cn if chinese else en, fill=color, font=_font(size, bold))

    def panel(x, y, w, h, crop, zoom):
        x0, y0, x1, y1 = crop
        img = Image.fromarray(cv2.cvtColor(im[y0:y1, x0:x1], cv2.COLOR_BGR2RGB))
        canvas.paste(img.resize((w, h), Image.Resampling.LANCZOS), (x, y))

        def pos(point):
            return tuple(
                round(v)
                for v in (
                    x + (point[0] - x0 + 0.5) * w / (x1 - x0),
                    y + (point[1] - y0 + 0.5) * h / (y1 - y0),
                )
            )

        if not zoom:
            points = [pos(p) for p in row["corners"]]
            for color, width in [("#071728", 7), (blue, 3)]:
                draw.line(points + [points[0]], fill=color, width=width)
            for u, v in points:
                draw.ellipse((u - 8, v - 8, u + 8, v + 8), fill=blue, outline="#071728", width=3)
        a, b = pos(row["requested_px"]), pos(row["center_px"])
        if zoom:
            draw.line([a, b], fill="#081424", width=8)
            draw.line([a, b], fill=white, width=3)
        u, v = a
        for color, width in [("#071728", 9), (orange, 5)]:
            draw.line((u - 12, v, u + 12, v), fill=color, width=width)
            draw.line((u, v - 12, u, v + 12), fill=color, width=width)
        u, v = b
        draw.ellipse((u - 9, v - 9, u + 9, v + 9), fill=teal, outline="#071728", width=3)

    x, y = row["requested_px"]
    left = max(0, min(x - 360, 560))
    top = max(60, min(y - 270, 114))
    text(42, 23, "落点投影与选向框核对", "Projected drop and selector", 40, white, True)
    tag = f"{row['round']}    /    {row['stage']}    /    {row['slot']}    /    {row['selector']}"
    text(44, 82, tag, tag, 22, muted)
    panel(44, 140, 920, 690, (left, top, left + 720, top + 540), False)
    mid = row["center_px"]
    cx, cy = round((mid[0] + x) / 2), round((mid[1] + y) / 2)
    panel(1006, 140, 510, 330, (cx - 51, cy - 33, cx + 51, cy + 33), True)
    text(1005, 75, "局部放大  5×", "Detail  5x", 25, muted, True)
    text(
        1005,
        491,
        f"偏差  {row['offset_px']:.2f} px",
        f"Offset   {row['offset_px']:.2f} px",
        38,
        white,
        True,
    )
    text(1006, 565, f"＋  拖动终点   ({x}, {y})", f"+  Drop   ({x}, {y})", 27, orange, True)
    text(
        1006,
        619,
        f"●  角点均值   ({mid[0]:.2f}, {mid[1]:.2f})",
        f"Center   ({mid[0]:.2f}, {mid[1]:.2f})",
        26,
        teal,
        True,
    )
    text(1006, 672, "◆  选向框四角", "Selector vertices", 26, blue, True)
    text(
        1006,
        748,
        f"{row['operator']}   /   目标格 {row['tile']}   /   {row['direction']}",
        f"Tile {row['tile']}   /   {row['direction']}",
        23,
        muted,
    )
    text(1006, 793, "原图 1280 × 720，坐标单位为像素。", "Source   1280 x 720 px", 22, muted)
    canvas.save(out)


def _summary_md(results):
    lines = [
        "# 两轮选向框与拖动终点复核",
        "",
        "DeepSeek 给出干员、格坐标与方向。客户端根据本地地图、格位高度与拖动相机计算像素，ADB 接收触控指令。测量点为选向框四角的算术平均，残差为该点到实际下发拖动终点的欧氏距离。这里没有游戏服务端返回的像素真值或独立人工标注。",
        "",
        "| 轮次 | 已封存局 | 授权 | 有选向帧 | 可测 | 未测 | 超 32 px | 中位 / P95 px | 可测中达标 | 全帧中达标 | 有成功回执 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]

    def fraction(a, b):
        return f"{a}/{b} ({a / b:.2%})" if b else "—"

    for r in results:
        s = r["stats"]
        quant = f"{s['median_px']:.2f} / {s['p95_px']:.2f}" if s["measured"] else "—"
        lines.append(
            f"| {r['round']} | {r['closed']}/28 | {s['authorized']} | {s['selectors']} | {s['measured']} | {s['unmeasured']} | {s['over_32']} | {quant} | {fraction(s['within_32'], s['measured'])} | {fraction(s['within_32'], s['selectors'])} | {s['confirmed']} |"
        )
    lines.extend(
        [
            "",
            "每个首次选向截图计一次。超时、中断和未放下的尝试保留。P95 对可测偏差线性插值。补发选向不重复计样本。重投影一致只说明坐标计算与日志一致，32 px 为运行阈值，超限属疑似偏格。达标不能证明最终格位、方向或通关。",
            "",
            "[逐次坐标与回执](coordinates.csv) · [完整复算结果](summary.json)",
        ]
    )
    for r in results:
        s = r["stats"]
        lines.extend(
            [
                "",
                f"## {r['round']}",
                "",
                f"无选向图 {s['no_selector']} 次，未放下 {s['no_placement']} 次，含画外角点 {s['clipped']} 次，选向补发 {s['retried']} 次。重投影与指令相同 {s['projected_match']}/{s['selectors']}，OpenCV 再检测重现原四角 {s['reproduced']}/{s['measured']}。",
            ]
        )
        if r["missing"]:
            lines.append("未封存局不计入本次复算，名单见 summary.json。")
        if r["example"]:
            lines.extend(["", f"![选向框和落点]({r['example']})"])
    return "\n".join(lines) + "\n"


def export(root, out):
    root, out = Path(root), Path(out)
    cv2.setNumThreads(1)
    results = [read_round(root, name) for name in ROUNDS]
    rows = [row for r in results for row in r["rows"]]
    _check(rows, "没有已封存的放置记录")
    _check(
        not any(out.resolve().is_relative_to((root / "runs" / n).resolve()) for n in ROUNDS),
        "输出须在原始轮次目录外",
    )
    out.mkdir(parents=True, exist_ok=False)
    for r in results:
        candidates = [
            x
            for x in r["rows"]
            if x["recheck"]
            and not x["clipped"]
            and all(72 <= p[1] <= 642 for p in x["corners"])
            and x["offset_px"] < 45
        ]
        if candidates:
            sample = min(candidates, key=lambda x: abs(x["offset_px"] - r["stats"]["median_px"]))
            folder = root / "runs" / r["round"] / "runs" / sample["slot"]
            r["example"] = r["round"] + ".png"
            r["example_slot"] = sample["slot"]
            r["example_frame"] = sample["selector"]
            overlay(_decode(folder, sample["selector"]), sample, out / r["example"])
    with (out / "coordinates.csv").open("x", encoding="utf-8-sig", newline="") as stream:
        table = csv.DictWriter(stream, fieldnames=rows[0])
        table.writeheader()
        for row in rows:
            table.writerow(
                {
                    k: json.dumps(v, ensure_ascii=False) if isinstance(v, list) else v
                    for k, v in row.items()
                }
            )
    (out / "summary.json").write_text(_json(results), encoding="utf-8")
    (out / "report.md").write_text(_summary_md(results), encoding="utf-8")
    return [{k: v for k, v in result.items() if k != "rows"} for result in results]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(_json(export(args.root, args.out)))
