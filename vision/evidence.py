"""从本次识别结果生成 A/C 的交接文件、标定叠图、重排与错例证据。"""

import csv
import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np

from contracts import check

from .evaluate import evaluate
from .feedback import compare_deploy
from .geometry import VIEWS
from .images import crop, read_image, save_image

GROUND = (188, 236, 60)
HIGH = (84, 188, 255)
WHITE = (243, 248, 248)
RED = (98, 104, 245)


def dump(path, obj):
    Path(path).write_text(
        json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8"
    )


def _caption(img, text, point, color=WHITE, scale=0.49):
    for stroke, ink in [(3, (28, 21, 14)), (1, color)]:
        cv2.putText(img, text, point, cv2.FONT_HERSHEY_SIMPLEX, scale, ink, stroke, cv2.LINE_AA)


def draw_grid(vision, img, view, marks=()):
    geo = vision.geo
    shown = img.copy()
    for tile in vision.tiles:
        pts = np.int32(geo.polygon(view, tile))
        ink = GROUND if geo.layer(tile) == "ground" else HIGH
        cv2.polylines(shown, [pts], True, ink, 2, cv2.LINE_AA)
        p = geo.grid_center(geo.calibration_id(view), tile)
        cv2.drawMarker(shown, p, ink, cv2.MARKER_CROSS, 16, 2, cv2.LINE_AA)
        _caption(shown, f"{tile[0]},{tile[1]}", (p[0] - 14, p[1] + 23), ink)
    for mark in marks:
        pt = [round(n) for n in mark["pixel"]]
        cv2.circle(shown, pt, 7, WHITE, 2, cv2.LINE_AA)
    return shown


def draw_ranges(vision, img, view, tile, name):
    geo = vision.geo
    op = vision.config["operators"][name]
    p = geo.grid_center(geo.calibration_id(view), tile)
    if geo.layer(tile) != op["layer"]:
        raise ValueError("干员和展示格的高度不一致")
    panels = []
    for direction, delta in zip(
        ("up", "right", "down", "left"), ((0, -1), (1, 0), (0, 1), (-1, 0)), strict=True
    ):
        picture = img.copy()
        mask = picture.copy()
        for at in geo.coverage(tile, op["range"], direction):
            pts = np.int32(geo.polygon(view, at))
            cv2.fillConvexPoly(mask, pts, GROUND, cv2.LINE_AA)
            cv2.polylines(picture, [pts], True, GROUND, 2, cv2.LINE_AA)
        picture = cv2.addWeighted(picture, 0.6, mask, 0.4, 0)
        cv2.polylines(picture, [np.int32(geo.polygon(view, tile))], True, HIGH, 3, cv2.LINE_AA)
        length = geo.cell_width(view, tile) * 0.42
        end = [round(a + length * b) for a, b in zip(p, delta, strict=True)]
        cv2.arrowedLine(picture, p, end, WHITE, 5, cv2.LINE_AA, tipLength=0.45)
        panel = cv2.copyMakeBorder(picture, 48, 0, 2, 2, cv2.BORDER_CONSTANT, value=(25, 18, 12))
        _caption(panel, direction.upper(), (24, 33), WHITE, 0.84)
        panels.append(panel)
    return np.vstack([np.hstack(panels[:2]), np.hstack(panels[2:])])


def _annotate(vision, img, state):
    pic = img.copy()
    for key in ("cost", "life", "kills", "bar"):
        x, y, w, h = vision.config["roi"][key]
        ink = GROUND if key == "bar" or state[key] is not None else RED
        cv2.rectangle(pic, (x, y), (x + w - 1, y + h - 1), ink, 2)
    for card in state["cards"]:
        x, y = card["center"]
        ink = GROUND if card["available"] else HIGH
        cv2.drawMarker(pic, (x, y), ink, cv2.MARKER_CROSS, 20, 2)
    return pic


def inspect_one(vision, folder, image, view, out, index=0, start_ms=0):
    """导出合法的 frame/state 事件对；额外分数不写入 v1 事件。"""
    out.mkdir(exist_ok=True, parents=True)
    run_id = f"vision-{vision.source}"
    frame = check(
        dict(
            event="frame",
            run_id=run_id,
            t_ms=start_ms,
            frame_id=index,
            image=image,
            size=list(vision.size),
            view=view,
        )
    )
    start = perf_counter()
    fields, detail = vision.inspect(folder, frame)
    event = check(
        dict(
            event="state",
            run_id=run_id,
            t_ms=start_ms + round((perf_counter() - start) * 1000),
            frame_id=index,
            **fields,
        )
    )
    dump(out / "state.json", event)
    dump(out / "details.json", detail)
    dump(out / "frame.json", frame)
    img = read_image(folder, image)
    if detail["view"] == "battle":
        save_image(out / "annotated.png", _annotate(vision, img, event))
    if detail["view"] in VIEWS and fields["calib_id"]:
        save_image(out / "grid.png", draw_grid(vision, img, detail["view"]))
    return event, detail


def _cases(vision, folder, out):
    with (out / "costs.csv").open(encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    mistakes = []
    for n, row in enumerate(rows, 1):
        if row["passed"] == "True":
            continue
        img = read_image(folder, row["image"])
        x, y, w, h = vision.config["roi"]["cost"]
        cv2.rectangle(img, (max(0, x - 3), max(0, y - 3)), (x + w + 2, y + h + 2), RED, 2)
        filename = f"cost-error-{n:02}.png"
        save_image(out / filename, img)
        mistakes.append(dict(row, overlay=filename))
    dump(out / "errors.json", mistakes)


def review(vision, labels_path, out):
    """按标签评分后单独绘图。所有预测均来自原帧。"""
    summary = evaluate(vision, labels_path, out)
    folder = labels_path.parent
    labels = json.loads(labels_path.read_text(encoding="utf-8-sig"))
    r = labels["reorder"]
    strips = []
    for key in ("before", "after"):
        name = r[key]
        index = next(i for i, f in enumerate(labels["frames"]) if f["image"] == name)
        state, _ = inspect_one(vision, folder, name, "battle", out / key, index)
        pic = read_image(folder, name)
        marked = _annotate(vision, pic, state)
        bx, by, bw, bh = vision.config["roi"]["bar"]
        strip = cv2.copyMakeBorder(
            crop(marked, [bx, by, bw, bh]),
            0,
            36,
            0,
            0,
            cv2.BORDER_CONSTANT | cv2.BORDER_ISOLATED,
            value=(25, 18, 12),
        )
        for card in state["cards"]:
            if card["name"] == r["name"]:
                x, y = card["center"]
                cv2.drawMarker(
                    strip, (x - bx, y - by), WHITE, cv2.MARKER_DIAMOND, 21, 2, cv2.LINE_AA
                )
                label = f"{x}, {y}"
                _caption(strip, label, (max(2, x - bx - 32), bh + 24), WHITE)
        strips.append(strip)
    save_image(out / "reorder.png", np.vstack(strips))
    _cases(vision, folder, out)
    geo = vision.geo
    mapping = {}
    for view in VIEWS:
        rows = [c for c in labels["centers"] if c["view"] == view]
        code = geo.calibration_id(view)
        mapping[view] = dict(
            calib_id=code,
            fit_max_px=geo.fit_errors[view],
            centers=[
                dict(tile=t, layer=geo.layer(t), pixel=geo.grid_center(code, t))
                for t in vision.tiles
            ],
        )
        if rows:
            image = rows[0]["image"]
            img = read_image(folder, image)
            marks = [c for c in rows if c["image"] == image]
            save_image(out / f"grid-{view}.png", draw_grid(vision, img, view, marks))
    dump(out / "mapping.json", dict(source=vision.source, size=vision.size, views=mapping))
    op = vision.config["operators"][r["removed"]]
    tiles = vision.config["tiles"][op["layer"]]
    if tiles:
        picture = draw_ranges(
            vision, read_image(folder, r["before"]), "battle", tiles[0], r["removed"]
        )
        save_image(out / "ranges.png", picture)
        dump(
            out / "ranges.json",
            dict(
                operator=r["removed"],
                tile=tiles[0],
                source=vision.source,
                coverage={
                    d: geo.coverage(tiles[0], op["range"], d)
                    for d in ("up", "right", "down", "left")
                },
            ),
        )
    return summary


def fixture_feedback(vision, folder):
    """仅在合成 demo 上对照指定动作。真实局必须使用 C 的动作与时间戳。"""
    if vision.source != "synthetic":
        raise ValueError("合成动作禁止用于采集帧")
    out = folder / "evidence"
    before = json.loads((out / "before" / "state.json").read_text(encoding="utf8"))
    action = check(
        dict(
            event="action",
            run_id=before["run_id"],
            frame_id=before["frame_id"],
            t_ms=before["t_ms"] + 1,
            action_id="fixture-action",
            type="deploy",
            operator="岩",
            tile=[2, 2],
            direction="right",
        )
    )
    after, detail = inspect_one(
        vision, folder, "holdout/02.png", "battle", out / "after", 1, action["t_ms"] + 100
    )
    evidence = compare_deploy(action, before, after, detail)
    dump(out / "feedback.json", dict(source=vision.source, action=action, evidence=evidence))
    return evidence
