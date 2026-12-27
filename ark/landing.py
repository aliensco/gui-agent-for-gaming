"""离线复核 1-7 单次演习中的部署落点。仅读取保存的事件和 PNG。"""

import argparse
import hashlib
import json
import math
from pathlib import Path

import cv2
import numpy as np

from ark.pilot import HIGH, center
from vision.images import save_image

BASELINE = "026-view.png"
CHECKS = ("042-view.png", "049-after-speed.png")
BAR_OFFSET = 36


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def bars(image):
    """在战场范围寻找连续的青蓝色细条，排除底部卡栏、顶部 HUD 及短装饰。"""
    _require(image.shape == (720, 1280, 3), "仅支持 1280×720 原图")
    mask = cv2.inRange(image, (210, 170, 90), (245, 208, 130))
    mask[:100] = 0
    mask[590:] = 0
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (25, 3))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    result = []
    for row in stats[1:]:
        x, y, w, h, area = map(int, row)
        if 65 <= w <= 95 and 3 <= h <= 7 and area >= 0.90 * w * h:
            result.append(dict(rect=[x, y, w, h], midpoint=[x + (w - 1) / 2, y + (h - 1) / 2]))
    return result


def _remaining(before, after):
    """从后帧中移除已存在的生命条，不用预期目标格筛选新条。"""
    remaining = list(after)
    for old in before:
        matches = [bar for bar in remaining if math.dist(old["midpoint"], bar["midpoint"]) <= 8]
        _require(len(matches) == 1, "已有生命条丢失或重叠，无法归因")
        remaining.remove(matches[0])
    return remaining


def locate(bar, high):
    """仅使用生命条、层级及相机模型。全图搜索，不把手势目标当作候选先验。"""
    x, y = bar["midpoint"]
    foot = [x, y - BAR_OFFSET]
    distances = []
    for row in range(7):
        for col in range(11):
            pixel = center(col, row, high=high)
            distances.append((math.dist(pixel, foot), [col, row], pixel))
    error, tile, pixel = min(distances)
    neighbor = center(tile[0] + (1 if tile[0] < 10 else -1), tile[1], high=high)
    width = math.dist(pixel, neighbor)
    _require(error < width / 4, "生命条远离最近投影中心，落点未知")
    return dict(
        tile=tile,
        center=list(pixel),
        foot_estimate=foot,
        residual_px=round(error, 3),
        residual_cells=round(error / width, 4),
    )


def _score(area, template):
    scores = cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED)
    return round(float(scores.max()), 5)


def measure(decision, before, after, choice):
    """比较决策卡、拖动前原卡和落地后整排头像，并定位唯一新增生命条。"""
    x, name = choice["x"], choice["operator"]
    _require(32 <= x <= 1248, "卡片越界")
    original = decision[638:708, x - 32 : x + 32]
    card = before[638:708, x - 32 : x + 32]
    _require(cv2.meanStdDev(card)[1].max() > 12, "卡片缺少纹理")
    pre_score = _score(card, original)
    post_score = _score(after[625:716], card)
    _require(pre_score >= 0.85 and post_score < 0.75, "无可靠的原卡消失证据")
    old, current = bars(before), bars(after)
    added = _remaining(old, current)
    _require(len(added) == 1, "新增生命条数量不唯一")
    projection = locate(added[0], name in HIGH)
    observed = projection["tile"]
    target = list(map(int, choice["tile"].split(",")))
    delta = [a - b for a, b in zip(observed, target, strict=True)]
    return dict(
        operator=name,
        requested_tile=target,
        requested_center=list(center(*target, high=name in HIGH)),
        observed_tile=observed,
        delta_cells=delta,
        matched=target == observed,
        direction_requested=choice["direction"],
        direction_observed=None,
        direction_verified=False,
        original_card_score=pre_score,
        highest_remaining_card_score=post_score,
        bars_before=len(old),
        bars_after=len(current),
        new_bar=added[0],
        projection=projection,
    )


def _one(events, kind, suffix):
    matches = [
        e
        for e in events
        if e["event"] == kind and e.get("image", e.get("reason", "")).endswith(suffix)
    ]
    _require(len(matches) == 1, f"找不到唯一记录 {kind} {suffix}")
    return matches[0]


def analyze(source):
    source = Path(source)
    raw = (source / "events.jsonl").read_bytes()
    events = [json.loads(line) for line in raw.splitlines()]
    frames = {e["image"]: e["sha256"] for e in events if e["event"] == "frame"}
    hashes = {}

    def read(name):
        _require(name in frames and Path(name).name == name, "帧未登记或文件名无效")
        data = (source / name).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        _require(digest == frames[name], f"帧摘要不符 {name}")
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        _require(img is not None and img.shape == (720, 1280, 3), f"帧尺寸错误 {name}")
        hashes[name] = digest
        return img

    empty = bars(read(BASELINE))
    _require(not empty, "空场基线含生命条")
    indices = [i for i, e in enumerate(events) if e["event"] == "decision"]
    _require(len(indices) == 4, "需要本次演习完整的四个提案")
    steps, pictures = [], []
    for i, stop in zip(indices, [*indices[1:], len(events)], strict=True):
        decision, batch = events[i], events[i:stop]
        choices, pick = decision["context"]["choices"], decision["response"]["pick"]
        _require(type(pick) is int and 1 <= pick <= len(choices), "提案索引无效")
        choice = choices[pick - 1]
        name = choice["operator"]
        drag = _one(batch, "dispatch", "place-" + name)
        face = _one(batch, "dispatch", "direction-" + choice["direction"])
        dropped = _one(batch, "returned", drag["reason"])
        faced = _one(batch, "returned", face["reason"])
        before, after = (
            _one(batch, "frame", suffix) for suffix in ("-pre-drop.png", "-feedback.png")
        )
        _require(
            decision["trace"]["image_sha256"] == frames[decision["image"]]
            and drag["frame"] == before["image"]
            and drag["params"][0] == choice["x"]
            and drag["kind"] == face["kind"] == "swipe"
            and decision["t_ms"]
            < before["t_ms"]
            <= drag["t_ms"]
            <= dropped["t_ms"]
            < face["t_ms"]
            <= faced["t_ms"]
            < after["t_ms"],
            "提案与派发记录不一致",
        )
        image, prior_image = read(after["image"]), read(before["image"])
        step = measure(read(decision["image"]), prior_image, image, choice)
        _require(step["bars_before"] == len(steps), "前帧生命条计数不连续")
        _require(
            not _remaining([s["new_bar"] for s in steps], bars(prior_image)),
            "前帧占位变化",
        )
        step.update(
            decision=decision["image"],
            before=before["image"],
            after=after["image"],
            dispatched_drop=drag["params"][2:4],
            feedback_ms=after["t_ms"],
        )
        steps.append(step)
        pictures.append(image)

    checks = []
    for name in CHECKS:
        observed = bars(read(name))
        at = _one(events, "frame", name)["t_ms"]
        prior = [s for s in steps if s["feedback_ms"] < at]
        _require(len(observed) == len(prior), f"复查帧生命条数量不符 {name}")
        _require(not _remaining([s["new_bar"] for s in prior], observed), "复查出现额外占位")
        checks.append(dict(image=name, bars=observed, persisted=len(prior)))
    matched = sum(s["matched"] for s in steps)
    return dict(
        scope="offline-1-7-supervised-pilot",
        events_sha256=hashlib.sha256(raw).hexdigest(),
        frame_sha256=hashes,
        baseline=dict(image=BASELINE, bars=empty),
        steps=steps,
        checks=checks,
        summary=dict(
            observed=len(steps), matched=matched, shifted=len(steps) - matched, direction_verified=0
        ),
    ), pictures


def _overlay(report, images):
    canvas = np.full((1024, 1120, 3), (34, 26, 18), np.uint8)
    teal, amber, white = (177, 239, 67), (54, 160, 255), (236, 241, 245)

    def label(txt, xy, color, scale=0.56):
        cv2.putText(canvas, txt, xy, 0, scale, color, 1, cv2.LINE_AA)

    label("1-7    /    LANDING REVIEW", (20, 32), white, 0.74)
    label("+ Projected center       [ ] New HP bar", (453, 30), teal)
    label("X Missed target", (920, 30), amber)
    for i, (step, image) in enumerate(zip(report["steps"], images, strict=True)):
        left, top = 16 + 556 * (i % 2), 96 + 455 * (i // 2)
        start = ",".join(map(str, step["requested_tile"]))
        end = ",".join(map(str, step["observed_tile"]))
        status = "MATCH" if step["matched"] else "OFFSET"
        label(
            f"{i + 1:02}   FRAME {step['after'][:3]}      ({start})  ->  ({end})",
            (left, top - 14),
            white,
        )
        label(status, (left + 430, top - 14), teal if step["matched"] else amber)
        pic = image.copy()
        x, y, w, h = step["new_bar"]["rect"]
        cv2.rectangle(pic, (x - 4, y - 4), (x + w + 3, y + h + 3), teal, 2)
        point = tuple(step["projection"]["center"])
        if not step["matched"]:
            dest = tuple(step["requested_center"])
            cv2.drawMarker(pic, dest, amber, cv2.MARKER_TILTED_CROSS, 26, 3)
            cv2.arrowedLine(pic, (dest[0] + 18, dest[1]), (point[0] - 18, point[1]), amber, 2)
        cv2.drawMarker(pic, point, teal, cv2.MARKER_CROSS, 26, 2)
        canvas[top : top + 401, left : left + 532] = pic[100:501, 40:572]
    checks = "     ".join(f"{e['image'][:3]}: {e['persisted']} bars" for e in report["checks"])
    label(f"Later frames    {checks}", (18, 995), white)
    label("Directions not verified    /    One supervised run", (620, 995), white)
    return canvas


def run(source, out):
    report, images = analyze(source)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    save_image(out / "overlay.png", _overlay(report, images))
    (out / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("runs/ark-17-pilot"))
    parser.add_argument("--out", type=Path, default=Path("runs/ark-landing"))
    args = parser.parse_args()
    print(json.dumps(run(args.source, args.out)["summary"]))
