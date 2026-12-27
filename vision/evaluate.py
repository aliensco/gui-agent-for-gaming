"""B 岗留出集复核。人工标注只参与计分，绝不传给 OCR 或单应拟合。"""

import csv
import json
from hashlib import sha256
from math import dist
from pathlib import Path
from time import perf_counter
from typing import Annotated, Literal

import cv2
import numpy as np
from pydantic import Field, FiniteFloat, NonNegativeInt

from contracts import Point, Record, Text

Pixel = Annotated[list[FiniteFloat], Field(min_length=2, max_length=2)]


class Observation(Record):
    image: Text
    view: Literal["battle", "drag", "direction"]


class Reading(Observation):
    cost: NonNegativeInt
    life: NonNegativeInt | None = None
    kills: NonNegativeInt | None = None


class Center(Observation):
    tile: Point
    pixel: Pixel


class Reorder(Record):
    before: Text
    after: Text
    name: Text
    removed: Text
    before_center: Pixel
    after_center: Pixel
    tolerance_px: FiniteFloat = Field(ge=0)


class Labels(Record):
    source: Literal["synthetic", "capture"]
    frames: list[Reading] = Field(min_length=1)
    centers: list[Center] = Field(min_length=1)
    reorder: Reorder


def _validate(vision, folder, labels):
    if labels.source != vision.source:
        raise ValueError("留出集与标定配置的来源不同")
    views = {f.image: f.view for f in labels.frames}
    if len(views) != len(labels.frames):
        raise ValueError("费用帧重复")
    r = labels.reorder
    if (
        r.before == r.after
        or r.name == r.removed
        or any(views.get(name) != "battle" for name in (r.before, r.after))
        or dist(r.before_center, r.after_center) <= r.tolerance_px
    ):
        raise ValueError("重排需两张不同的战斗费用帧、两名干员和可区分的目标位置")
    seen = set()
    for c in labels.centers:
        if views.setdefault(c.image, c.view) != c.view:
            raise ValueError(f"同一图像标注了不同视角: {c.image}")
        key = (c.view, *c.tile)
        if key in seen:
            raise ValueError(f"同视角格心重复: {key}")
        controls = vision.geo.control_points[c.view, vision.geo.layer(c.tile)]
        if (c.tile[0] + 0.5, c.tile[1] + 0.5) in controls:
            raise ValueError(f"已用于拟合的格心不能计入留出集: {key}")
        seen.add(key)
    w, h = vision.size
    for x, y in [r.before_center, r.after_center, *(c.pixel for c in labels.centers)]:
        if not (0 <= x < w and 0 <= y < h):
            raise ValueError(f"标注像素越界: {[x, y]}")

    # 允许在同一帧上标多个不同的格心。文件改名或无损重编码不算新样本。
    hashes = {}
    pixels = set()
    for name in views:
        path = (folder / name).resolve()
        if Path(name).is_absolute() or not path.is_relative_to(folder) or not path.is_file():
            raise ValueError(f"无效的留出图路径: {name}")
        data = path.read_bytes()
        image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) if data else None
        if image is None or image.shape[:2] != (h, w):
            raise ValueError(f"图像损坏或分辨率与标定不符: {name}")
        digest = sha256(data).hexdigest()
        pixel_hash = sha256(image.tobytes()).hexdigest()
        if digest in vision.reference_hashes or pixel_hash in vision.reference_pixels:
            raise ValueError(f"标定图不能计入留出集: {name}")
        if pixel_hash in pixels:
            raise ValueError(f"留出集包含重复图像: {name}")
        hashes[name] = digest
        pixels.add(pixel_hash)
    return hashes


def _reorder(r, states, after_detail):
    before, after = [states[name]["cards"] for name in (r.before, r.after)]
    measured = []
    for cards in (before, after):
        matches = [c["center"] for c in cards if c["name"] == r.name]
        measured.append(matches[0] if len(matches) == 1 else None)
    expected = [r.before_center, r.after_center]
    errors = [dist(p, q) if p else None for p, q in zip(measured, expected, strict=True)]
    # 冲突、重复的头像也会被过滤出 cards，只有匹配峰本身消失才算退场。
    peak = after_detail["scores"]["avatars"].get(r.removed)
    disappeared = (
        peak is not None
        and peak < after_detail["avatar_threshold"]
        and sum(card["name"] == r.removed for card in before) == 1
        and all(card["name"] != r.removed for card in after)
    )
    return dict(
        **r.model_dump(),
        predicted_before=measured[0],
        predicted_after=measured[1],
        errors_px=errors,
        disappeared=disappeared,
        removed_peak_after=peak,
        passed=disappeared
        and measured[0] != measured[1]
        and all(e is not None and e <= r.tolerance_px for e in errors),
    )


def _write_csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def evaluate(vision, labels_path: Path, out: Path) -> dict:
    """生成两张逐项误差表和重排、汇总 JSON。未知费用计入分母，几何按标注视角独立复核。"""
    labels_path, out = Path(labels_path).resolve(), Path(out)
    folder = labels_path.parent
    labels = Labels.model_validate_json(labels_path.read_text(encoding="utf-8-sig"))
    source = labels.source
    hashes = _validate(vision, folder, labels)
    costs, centers, states, detected = [], [], {}, {}
    for i, f in enumerate(labels.frames):
        frame = dict(image=f.image, view=f.view, size=list(vision.size), frame_id=i)
        start = perf_counter()
        state, detail = vision.inspect(folder, frame)
        elapsed = (perf_counter() - start) * 1000
        states[f.image] = state
        if f.image == labels.reorder.after:
            after_detail = detail
        detected[f.image] = detail["view"]
        cost = state["cost"]
        costs.append(
            dict(
                source=source,
                image=f.image,
                view=f.view,
                detected_view=detail["view"],
                expected=f.cost,
                predicted=cost,
                error=cost - f.cost if cost is not None else None,
                score=detail["scores"]["cost"],
                passed=cost == f.cost,
                expected_life=f.life,
                predicted_life=state["life"],
                expected_kills=f.kills,
                predicted_kills=state["kills"],
                reasons=" | ".join(detail["reasons"]),
                elapsed_ms=round(elapsed, 3),
                sha256=hashes[f.image],
            )
        )
    for c in labels.centers:
        # 视角识别与投影分别报告，便于区分镜头误判和单应拟合误差。
        if c.image not in detected:
            frame = dict(
                image=c.image, view="unknown", size=list(vision.size), frame_id=len(detected)
            )
            _, detail = vision.inspect(folder, frame)
            detected[c.image] = detail["view"]
        centers.append(
            dict(
                source=source,
                image=c.image,
                view=c.view,
                detected_view=detected[c.image],
                view_match=detected[c.image] == c.view,
                layer=vision.geo.layer(c.tile),
                tile=c.tile,
                expected=c.pixel,
                **vision.geo.measure(c.view, c.tile, c.pixel),
                calib_id=vision.geo.calibration_id(c.view),
                sha256=hashes[c.image],
            )
        )

    reorder = dict(source=source, **_reorder(labels.reorder, states, after_detail))
    layers = sorted({row["layer"] for row in centers})
    cost_ok = sum(row["passed"] for row in costs)
    center_ok = sum(row["passed"] for row in centers)
    cost_passed = len(costs) >= 20 and cost_ok * 10 >= 9 * len(costs)
    center_passed = (
        len(centers) >= 10
        and center_ok * 10 >= 9 * len(centers)
        and set(layers) == {"ground", "high"}
    )
    p50, p95 = np.percentile([r["elapsed_ms"] for r in costs], [50, 95])
    summary = dict(
        source=source,
        scope="合成数据仅验证流程，不能作为实机成绩" if source == "synthetic" else "采集帧离线复核",
        cost_correct=cost_ok,
        cost_n=len(costs),
        cost_passed=cost_passed,
        cost_unknown=sum(r["predicted"] is None for r in costs),
        center_correct=center_ok,
        center_n=len(centers),
        center_passed=center_passed,
        center_view_correct=sum(r["view_match"] for r in centers),
        layers=layers,
        reorder_passed=reorder["passed"],
        passed=cost_passed and center_passed and reorder["passed"],
        p50_ms=round(float(p50), 3),
        p95_ms=round(float(p95), 3),
    )
    for field in ("life", "kills"):
        subset = [r for r in costs if r[f"expected_{field}"] is not None]
        summary[f"{field}_n"] = len(subset)
        summary[f"{field}_correct"] = sum(
            r[f"expected_{field}"] == r[f"predicted_{field}"] for r in subset
        )
    out.mkdir(parents=True, exist_ok=True)
    _write_csv(out / "costs.csv", costs)
    _write_csv(out / "centers.csv", centers)
    for name, result in (("summary", summary), ("reorder", reorder)):
        text = json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False)
        (out / f"{name}.json").write_text(text + "\n", encoding="utf-8")
    return summary
