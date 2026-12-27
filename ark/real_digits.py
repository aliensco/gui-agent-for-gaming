"""离线验证 1-7 演习中普通视角的 HUD 字符。仅接受本地已保存的 1280×720 PNG。"""

import hashlib
import html
import json
import os
import re
from collections import Counter
from pathlib import Path
from urllib.parse import quote

import cv2
import numpy as np

SOURCE = Path("runs/ark-17-pilot")
OUTPUT = Path("runs/ark-real-digits")
FIELDS = ("cost", "slots", "kills", "total", "life")
# 人工按原图抄录，顺序与 FIELDS 相同。两组文件互斥。
TRAIN = {
    "027-decision.png": (18, 8, 0, 41, 10),
    "028-pre-drop.png": (20, 8, 0, 41, 10),
    "031-feedback.png": (14, 7, 0, 41, 10),
    "038-pre-drop.png": (33, 6, 8, 41, 10),
    "042-view.png": (20, 5, 10, 41, 10),
}
TEST = {
    "026-view.png": (11, 8, 0, 41, 10),
    "032-decision.png": (20, 7, 0, 41, 10),
    "033-pre-drop.png": (22, 7, 0, 41, 10),
    "036-feedback.png": (24, 6, 4, 41, 10),
    "037-decision.png": (31, 6, 6, 41, 10),
    "041-feedback.png": (13, 5, 8, 41, 10),
    "043-decision.png": (32, 5, 13, 41, 10),
    "044-pre-drop.png": (34, 5, 15, 41, 10),
    "047-feedback.png": (17, 4, 15, 41, 10),
    "048-check.png": (18, 4, 15, 41, 10),
    "049-after-speed.png": (20, 4, 15, 41, 10),
    "late/capture-00001.png": (59, 4, 33, 41, 10),
    "late/capture-00002.png": (62, 4, 33, 41, 10),
}
# 坐标采用左闭右开 xyxy。斜杠左右同时分割，避免按一位或两位数预设位置。
BOXES = {
    "cost": (1201, 494, 1273, 538),
    "slots": (1238, 549, 1267, 575),
    "enemies": (540, 18, 620, 44),
    "life": (740, 18, 782, 44),
}
CARD = (695, 604, 724, 622)
CUTOFF, MIN_SIM, MARGIN = 145, 0.72, 0.04


def _load(path):
    data = path.read_bytes()
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.shape != (720, 1280, 3):
        raise ValueError("只支持该批 1280×720 战斗截图")
    return image, hashlib.sha256(data).hexdigest()


def _glyph(mask):
    h, w = mask.shape
    scale = 32 / max(h, w)
    dh, dw = round(h * scale), round(w * scale)
    canvas = np.zeros((36, 36), np.float32)
    y, x = (36 - dh) // 2, (36 - dw) // 2
    canvas[y : y + dh, x : x + dw] = cv2.resize(mask.astype(np.float32), (dw, dh))
    soft = cv2.GaussianBlur(canvas, (9, 9), 1.4)
    return cv2.normalize(soft, None).ravel()


def components(image, box, red=False):
    x0, y0, x1, y1 = box
    roi = image[y0:y1, x0:x1]
    gray = roi[:, :, 2] if red else roi.min(axis=2)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(
        (gray >= CUTOFF).astype(np.uint8), connectivity=8
    )
    found = []
    for i, (x, y, w, h, area) in enumerate(stats[1:].tolist(), 1):
        if h < 10 or area < 24:
            continue
        shape = labels[y : y + h, x : x + w] == i
        found.append(([x + x0, y + y0, w, h], _glyph(shape)))
    return sorted(found, key=lambda item: item[0][0])


def train(source):
    """拟合时只读取 TRAIN，收集同字体的跨字段单字符模板。"""
    bank = []
    digests = {}
    for filename, (cost, slots, kills, total, life) in TRAIN.items():
        image, digests[filename] = _load(source / filename)
        labels = dict(cost=str(cost), slots=str(slots), enemies=f"{kills}/{total}", life=str(life))
        if filename == "028-pre-drop.png":
            # 右下大字模板没有 9，使用同一训练帧下方干员卡片上清晰的 19。
            labels["card"] = "19"
        for region, text in labels.items():
            box = CARD if region == "card" else BOXES[region]
            parts = components(image, box, region == "life")
            if len(parts) != len(text):
                raise ValueError(f"模板字符数不匹配 {filename} {region}")
            for (rect, vec), symbol in zip(parts, text, strict=True):
                bank.append((symbol, vec, filename, region, rect))
    if {row[0] for row in bank} != set("0123456789/"):
        raise ValueError("缺少数字或斜杠模板")
    return bank, digests


def _match(vec, bank):
    scores = {}
    for i, (symbol, template, *_) in enumerate(bank):
        sim = min(1.0, float(vec @ template))
        scores[symbol] = max(scores.get(symbol, (-1, None)), (sim, i))
    first, second = sorted(scores, key=scores.get, reverse=True)[:2]
    top, index = scores[first]
    delta = top - scores[second][0]
    return dict(
        symbol=first if top >= MIN_SIM and delta >= MARGIN else "?",
        nearest=first,
        similarity=round(top, 5),
        gap=round(delta, 5),
        template=index,
    )


def predict(image, bank):
    """纯像素推断。输入中没有文件名、时间、帧号或人工标签。"""
    if image.shape != (720, 1280, 3):
        raise ValueError("输入尺寸不符")
    details = {}
    values = {k: None for k in FIELDS}
    for region, box in BOXES.items():
        parts = components(image, box, region == "life")
        hits = [dict(rect=rect, **_match(v, bank)) for rect, v in parts]
        text = "".join(hit["symbol"] for hit in hits)
        details[region] = dict(text=text, hits=hits)
        if region == "enemies":
            match = re.fullmatch(r"([0-9]{1,3})/([0-9]{1,3})", text)
            if match:
                values["kills"], values["total"] = map(int, match.groups())
        elif re.fullmatch(r"[0-9]{1,2}", text):
            values[region] = int(text)
    return values, details


def metrics(rows):
    stats = {}
    for key in FIELDS:
        unseen = [
            row
            for row in rows
            if row["label"][key] not in {r[FIELDS.index(key)] for r in TRAIN.values()}
        ]

        def exact(row):
            return row["predicted"][key] == row["label"][key]

        stats[key] = dict(
            n=len(rows),
            correct=sum(map(exact, rows)),
            rejected=sum(row["predicted"][key] is None for row in rows),
            distinct_values=sorted({row["label"][key] for row in rows}),
            unseen_n=len(unseen),
            unseen_correct=sum(map(exact, unseen)),
        )
    return dict(
        frames=len(rows),
        exact_frames=sum(row["predicted"] == row["label"] for row in rows),
        n=len(rows) * len(FIELDS),
        correct=sum(r["correct"] for r in stats.values()),
        rejected=sum(r["rejected"] for r in stats.values()),
        fields=stats,
    )


def evaluate(source=SOURCE):
    if set(TEST) & set(TRAIN):
        raise ValueError("模板与留出集合重叠")
    bank, train_sha = train(source)
    seen = set(train_sha.values())
    if len(seen) != len(TRAIN):
        raise ValueError("模板帧重复")
    cases = []
    for filename, label in TEST.items():
        image, digest = _load(source / filename)
        if digest in seen:
            raise ValueError("出现内容重复的输入帧")
        seen.add(digest)
        values, details = predict(image, bank)
        cases.append(
            dict(
                file=filename,
                sha256=digest,
                predicted=values,
                label=dict(zip(FIELDS, label, strict=True)),
                details=details,
            )
        )
    return dict(
        stage="1-7",
        scope="single rehearsal, manually selected normal camera frames, offline",
        actions=0,
        counts_toward_study=False,
        settings=dict(
            boxes_xyxy=BOXES, training_card_xyxy=CARD, cutoff=CUTOFF, min_sim=MIN_SIM, margin=MARGIN
        ),
        train=[
            dict(file=name, sha256=digest, label=dict(zip(FIELDS, TRAIN[name], strict=True)))
            for name, digest in train_sha.items()
        ],
        template_counts=dict(sorted(Counter(s for s, *_ in bank).items())),
        templates=[dict(symbol=s, file=f, region=r, rect=rect) for s, _, f, r, rect in bank],
        metrics=metrics(cases),
        cases=cases,
    )


def _page(report, source, out):
    def src(filename):
        return html.escape(quote(Path(os.path.relpath(source / filename, out)).as_posix()))

    def display(filename, box, zoom):
        x, y, x1, y1 = box
        w, h = x1 - x, y1 - y
        return (
            f'<svg width="{zoom * w}" height="{zoom * h}" viewBox="{x} {y} {w} {h}" overflow="hidden">'
            f'<image href="{src(filename)}" width="1280" height="720"/></svg>'
        )

    data = report["metrics"]
    page = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>1-7 演习 · 数字模板复核</title>
<style>
body{font:16px/1.55 system-ui;margin:auto;padding:28px 16px;max-width:1080px;
background:#0f1922;color:#e6f0f8;font-variant-numeric:tabular-nums}
h1,h2{line-height:1.25}h2{margin-top:36px}small{display:block;color:#b1c4d1}
strong,a,.ok{color:#74e4cc}a{text-underline-offset:4px}table{border-collapse:collapse;width:100%}
th,td{border-bottom:1px solid #324757;text-align:center;padding:9px 8px;white-space:nowrap}
th:first-child,td:first-child{text-align:left}tr:hover{background:#192f3d}td:first-child{font-size:14px}
.wrap{overflow:auto}svg{display:block;margin:4px auto;max-height:70px}
.bad{color:#ff9f94}.cards{display:flex;flex-wrap:wrap;gap:10px}
.cards span{background:#1e303e;border-radius:6px;display:grid;place-items:center;min-width:68px;padding:6px}
</style><h1>1-7 演习 · 数字模板复核</h1>"""
    page += f"""<p>本地 OpenCV · {len(report["train"])} 张模板帧 · {data["frames"]} 张留出帧 ·
    <strong>{data["correct"]} / {data["n"]} 项正确</strong> · {data["rejected"]} 项拒读</p>
    <p>仅一次演习的普通战斗视角。画面大小为 1280 × 720，按帧分开，背景和字形可能重复。
    全程总敌数和耐久不变。<a href="report.json">查看逐字符数据</a></p>
    <div class="wrap"><table><thead><tr><th>字段</th><th>命中 / 留出</th><th>不同取值数</th>
    <th>该字段训练未见值命中 / 次数</th></tr></thead><tbody>"""
    titles = ("部署费用", "剩余可部署", "击杀", "总敌数", "耐久")
    for name, title in zip(FIELDS, titles, strict=True):
        item = data["fields"][name]
        unseen = f"{item['unseen_correct']} / {item['unseen_n']}" if item["unseen_n"] else "—"
        page += f"""<tr><td>{title}</td><td>{item["correct"]} / {item["n"]}</td>
        <td>{len(item["distinct_values"])}</td><td>{unseen}</td></tr>"""
    page += '</tbody></table></div><h2>模板字符</h2><p>每类展示首个训练样本，括号为样本数。</p><div class="cards">'
    for symbol, count in report["template_counts"].items():
        sample = next(t for t in report["templates"] if t["symbol"] == symbol)
        x, y, w, h = sample["rect"]
        crop = display(sample["file"], (x - 1, y - 1, x + w + 1, y + h + 1), 2)
        page += f"<span>{crop}<b>{symbol} ({count})</b></span>"
    page += """
    </div><h2>留出帧逐项核对</h2>
    <p>每列依次为原图局部、识别值和人工值。击杀与总敌数共用原始读数区。点击文件名查看原图。</p>
    <div class="wrap"><table><thead><tr><th>留出文件</th><th>部署费用</th>
    <th>剩余可部署</th><th>击杀 / 总敌数</th><th>耐久</th></tr></thead><tbody>"""
    for row in report["cases"]:
        filename = row["file"]
        page += f'<tr><td><a href="{src(filename)}">{html.escape(filename)}</a></td>'
        for region, box in BOXES.items():
            keys = ("kills", "total") if region == "enemies" else (region,)
            guess = "/".join(
                "?" if row["predicted"][k] is None else str(row["predicted"][k]) for k in keys
            )
            truth = "/".join(str(row["label"][k]) for k in keys)
            cls = "ok" if truth == guess else "bad"
            zoom = 1.5 if region == "cost" else 2.5
            page += f'<td>{display(filename, box, zoom)}<b class="{cls}">{guess}</b><small>人工 {truth}</small></td>'
        page += "</tr>"
    return page + "</tbody></table></div></html>"


def run(source=SOURCE, out=OUTPUT):
    report = evaluate(source)
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    (out / "index.html").write_text(_page(report, source, out), encoding="utf-8")
    return report


if __name__ == "__main__":
    print(json.dumps(run()["metrics"], indent=2))
