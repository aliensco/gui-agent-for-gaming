"""两轮盲标截图的离线视觉评测。只调用纯识别函数，不访问设备、录像或模型。"""

import argparse
import csv
import json
import math
import random
import re
from collections import Counter, defaultdict
from hashlib import sha256
from io import StringIO
from pathlib import Path
from statistics import mean, median

import cv2
import numpy as np

from . import real_digits, round2, study
from . import transfer_vision as tv
from .round2_verify import PLANS, require

ROOT = Path(__file__).resolve().parents[1]
HUD = ("cost", "slots", "life", "kills", "total")
FIELDS = (*HUD, "practice")
KEY = ("slot", "file", "sha256")
SEED = 2026
TOLERANCE = 10
TEMPLATES = {
    "027-decision.png": "70e27e3164798c09169b10cdfa50dffe339f6348bb87a41f6273397052266e42",
    "028-pre-drop.png": "1ae7ecce7fe10663e950d3042a78e285bc4c23848576151ab26523295f669dbc",
    "031-feedback.png": "88c9fd5600fe04d9f8a6cf35ae4e51d5b23052e25114ae80fd0d559eec9c0219",
    "038-pre-drop.png": "85ef9d90ffa589818d54fe8b5de174712e5fff147c6ec06e6e53e49bc657eceb",
    "042-view.png": "51d79f38678f1c683952529afd3b68a5640a6cd76444ffaaabe9968189cebe66",
}
ROUND2_FILES = {
    "bar.png": "cd06406f3637b94faaaa889d0bce3a9eef72581787bf137845b2702dfc11f676",
    "icons.json": "0ea59db4908ea3416038d1366522e2990347a3558b6d6728690753cf6101a5e8",
    "cues.png": "64a571edec3644575897c445578373ed8f798d5bd0ae4dbeed6c225b3e1c21e5",
}


def digest(raw):
    return sha256(raw).hexdigest()


def checked(path):
    require(path.resolve() == path and path.is_file(), f"文件缺失或指向外部 {path.name}")
    return path.read_bytes()


def references():
    require(set(real_digits.TRAIN) == set(TEMPLATES), "数字模板集已改变")
    for root, entries in ((tv.SOURCE, TEMPLATES), (round2.CAL.resolve(), ROUND2_FILES)):
        for name, expected in entries.items():
            require(digest(checked(root / name)) == expected, f"模板摘要错误 {name}")
    return {1: set(tv.CARDS), 2: set(json.loads((round2.CAL / "icons.json").read_bytes()))}


def annotated_number(text, key):
    if text == "NA":
        return None
    require(
        re.fullmatch(r"[0-9]{1,3}", text) and (key != "practice" or text in ("0", "1")),
        f"{key} 须用非负整数或 NA，演习状态只能是 0、1 或 NA",
    )
    return int(text)


def annotations(folder):
    """Join independently sampled HUD and card sheets without silently dropping unmatched rows."""
    results = {}
    hashes = {}
    for file, fields in [("labels.csv", FIELDS), ("cards.csv", ("name", "x"))]:
        raw = checked(folder / file)
        hashes[file] = digest(raw)
        reader = csv.DictReader(StringIO(raw.decode("utf-8-sig"), newline=""))
        require(reader.fieldnames == [*KEY, *fields], f"{file} 表头不符")
        n = 0
        for row in reader:
            n += 1
            require(
                None not in row and all(v and v == v.strip() for v in row.values()),
                f"{file} 第 {reader.line_num} 行缺少字段或有额外空格",
            )
            slot, name, h = (row[k] for k in KEY)
            require(
                re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", slot)
                and re.fullmatch(r"[0-9]{3,}-[a-z-]+\.png", name)
                and re.fullmatch(r"[0-9a-fA-F]{64}", h),
                "标注索引格式不符",
            )
            entry = results.setdefault((slot, name), dict(sha256=h.lower(), labels=None, cards={}))
            require(entry["sha256"] == h.lower(), f"{slot}/{name} 两表摘要不符")
            if file == "labels.csv":
                require(entry["labels"] is None, f"{slot}/{name} 重复标注")
                entry["labels"] = {k: annotated_number(row[k], k) for k in FIELDS}
            else:
                card = row["name"]
                require(
                    re.fullmatch(
                        r"[\u3400-\u9fffA-Za-z0-9·][\u3400-\u9fffA-Za-z0-9· -]{0,39}", card
                    )
                    and card not in entry["cards"],
                    f"{slot}/{name} 卡名重复或不合法",
                )
                require(
                    re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", row["x"]) and 0 <= float(row["x"]) < 1280,
                    f"{slot}/{name} 横坐标不合法",
                )
                entry["cards"][card] = float(row["x"])
        require(n > 0, f"{file} 无有效行")
    return results, hashes


def eligible_frames(events, private_tail):
    starts = [
        i
        for i, e in enumerate(events)
        if e["event"] == "dispatch" and e["reason"] == "one_practice"
    ]
    require(len(starts) == 1, "演习启动事件不唯一")
    index = {}
    negatives = {}
    fid = 0
    for i, e in enumerate(events):
        if e["event"] in {"abort", "failed", "settlement", "result_title", "timeout", "end"}:
            break
        if e["event"] != "frame":
            continue
        fid += 1
        if private_tail and fid >= 34:
            break
        name = e["image"]
        m = re.fullmatch(
            r"([0-9]{3,})-(before|formation|transition|view|battle|pre-drop|"
            r"selector|feedback|no-placement|speed|retry|failure)\.png",
            name,
        )
        require(m and int(m[1]) == fid, "未登记的截图类型或帧序异常")
        if i < starts[0]:
            require(m[2] in {"formation", "before"} and m[2] not in negatives, "开局前出现非编队图")
            negatives[m[2]] = name
        index[name] = e["sha256"]
    negative = negatives.get("formation") or negatives.get("before")
    require(negative, "无开局前编队负例")
    return index, negative


def registration(root, slot, spec, number):
    folder = root / "runs" / slot
    raw = checked(folder / "events.jsonl")
    result = json.loads(checked(folder / "result.json"))
    settings = json.loads(checked(folder / "settings.json"))
    events = [json.loads(line) for line in raw.splitlines() if line.strip()]
    require(
        events
        and events[0]["event"] == "setup"
        and events[-1]["event"] == "end"
        and result["started"] is True
        and result["events_sha256"] == digest(raw)
        and result["settings_sha256"] == study._digest(study._json(settings))
        and all(
            r["slot"] == slot
            and r["stage"] == spec["stage"]
            and r["group"] == spec["group"]
            and r["mode"] == "ark-adb"
            for r in (result, events[0])
        ),
        f"{slot} 结果、设置或日志身份校验失败",
    )
    if number == 2:
        require(
            settings["cards_sha256"] == ROUND2_FILES["bar.png"]
            and settings["prices_sha256"] == ROUND2_FILES["icons.json"],
            "卡栏模板未与登记设置绑定",
        )
    index, negative = eligible_frames(events, number == 1 and slot == "E1-E1")
    return index, negative, digest(raw)


def load(folder, name, expected):
    raw = checked(folder / name)
    require(
        raw.startswith(b"\x89PNG\r\n\x1a\n") and digest(raw) == expected,
        f"{folder.name}/{name} 图片格式或摘要不符",
    )
    image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    require(image is not None and image.shape == (720, 1280, 3), "评测只接受完整 1280×720 PNG")
    return image


def predict(image, number):
    """Inputs are strictly pixels and the archived controller version, never any labels."""
    hud = tv.read_hud(image)
    cards = (tv.cards if number == 1 else round2.cardbar)(image, hud["cost"])
    practice = (tv.practice if number == 1 else round2.practice)(image)
    return {**hud, "practice": int(practice)}, cards


def card_rows(info, labels, predictions, bank):
    outputs = {card["name"]: card for card in predictions}
    require(len(outputs) == len(predictions), "预测有重复卡名")
    rows = []
    for name in sorted(set(labels) | set(outputs)):
        x = labels.get(name)
        pred = outputs.get(name)
        px = pred["center"][0] if pred else None
        err = abs(px - x) if px is not None and x is not None else None
        rows.append(
            dict(
                **info,
                name=name,
                in_bank=name in bank,
                truth_x=x,
                pred_x=px,
                available=pred["available"] if pred else None,
                status="unlabeled_prediction" if x is None else "miss" if pred is None else "hit",
                abs_error_px=err,
                within_10px=(err is not None and err <= TOLERANCE) if x is not None else None,
            )
        )
    return rows


def ratio(num, den):
    return num / den if den else None


def card_summary(rows):
    labeled = [r for r in rows if r["truth_x"] is not None]
    errors = sorted(r["abs_error_px"] for r in labeled if r["status"] == "hit")
    hits, n = len(errors), len(labeled)
    local = sum(r["within_10px"] for r in labeled)
    return dict(
        labeled=n,
        hits=hits,
        misses=n - hits,
        recall=ratio(hits, n),
        centers_within_10px=local,
        localization_rate=ratio(local, n),
        center_mae_on_hits=mean(errors) if hits else None,
        center_median_on_hits=median(errors) if hits else None,
        center_p95_on_hits=errors[math.ceil(0.95 * hits) - 1] if hits else None,
        unlabelled_predictions=len(rows) - n,
    )


def score_field(rows, key):
    valid = [r for r in rows if r[f"{key}_truth"] is not None]
    correct = sum(r[key + "_truth"] == r[key + "_pred"] for r in valid)
    rejected = sum(r[key + "_pred"] is None for r in valid)
    return dict(
        labeled=len(valid),
        na=len(rows) - len(valid),
        correct=correct,
        wrong=len(valid) - correct - rejected,
        rejected=rejected,
        accuracy=ratio(correct, len(valid)),
    )


def practice_summary(rows):
    values = score_field(rows, "practice")
    confusion = Counter((r["practice_truth"], r["practice_pred"]) for r in rows)
    return dict(
        **values,
        tp=confusion[1, 1],
        tn=confusion[0, 0],
        fp=confusion[0, 1],
        fn=confusion[1, 0],
        distinct_images=len({r["sha256"] for r in rows}),
    )


def summarize(frames, cards):
    blind = [r for r in frames if r["source"] == "blind" and r["hud_sheet"]]
    negatives = [r for r in frames if r["source"] == "formation"]
    fields = {k: score_field(blind, k) for k in HUD}
    complete = [r for r in blind if all(r[k + "_truth"] is not None for k in HUD)]
    hud_n = sum(s["labeled"] for s in fields.values())
    hud_ok = sum(s["correct"] for s in fields.values())
    return dict(
        labeled_frames=len(blind),
        labeled_trials=len({(r["round"], r["slot"]) for r in blind}),
        distinct_images=len({r["sha256"] for r in blind}),
        hud_fields=fields,
        hud_values=hud_n,
        hud_correct=hud_ok,
        hud_accuracy=ratio(hud_ok, hud_n),
        complete_hud_frames=len(complete),
        exact_hud_frames=sum(all(r[k + "_truth"] == r[k + "_pred"] for k in HUD) for r in complete),
        blind_practice=practice_summary(blind),
        formation_negatives=practice_summary(negatives),
        card_frames=sum(r["card_sheet"] for r in frames),
        cards=card_summary(cards),
        outside_bank=sorted(
            {r["name"] for r in cards if r["truth_x"] is not None and not r["in_bank"]}
        ),
        in_bank_cards=card_summary([r for r in cards if r["in_bank"]]),
        by_name={
            name: card_summary([r for r in cards if r["name"] == name])
            for name in sorted({r["name"] for r in cards})
        },
    )


def draw(image, predictions):
    """Draw only detector outputs. Leave the original pixels inside each HUD ROI untouched."""
    result = image.copy()
    teal, gold = (179, 246, 24), (7, 194, 255)
    boxes = [*real_digits.BOXES.values(), (602, 51, 677, 72), (1185, 35, 1234, 73)]
    for x, y, x2, y2 in boxes:
        for color, thickness in [((25, 27, 28), 4), (teal, 2)]:
            cv2.rectangle(result, (x - 5, y - 5), (x2 + 4, y2 + 4), color, thickness, cv2.LINE_AA)
    for card in predictions:
        x, y = card["center"]
        for color, thickness in [((25, 27, 28), 4), (gold, 2)]:
            cv2.rectangle(result, (x - 34, y - 37), (x + 34, y + 37), color, thickness, cv2.LINE_AA)
            cv2.drawMarker(result, (x, y), color, cv2.MARKER_CROSS, 13, thickness, cv2.LINE_AA)
    # Adjacent anti-aliased outlines can extend into another region by one pixel.
    for x, y, x2, y2 in boxes:
        result[y:y2, x:x2] = image[y:y2, x:x2]
    return result


def field_row(info, source, labels, pred, has_cards):
    row = dict(
        **info,
        source=source,
        hud_sheet=labels is not None and source == "blind",
        card_sheet=has_cards,
    )
    for k in FIELDS:
        actual = (labels or {}).get(k)
        value = pred.get(k)
        status = (
            "na"
            if actual is None
            else "rejected"
            if value is None
            else "correct"
            if value == actual
            else "wrong"
        )
        row.update({k + "_truth": actual, k + "_pred": value, k + "_status": status})
    return row


def evaluate_round(number, folder, bank):
    name = "formal28" if number == 1 else "round2c"
    root = ROOT / "runs" / name
    plan = study._unlock(root / "study.json")
    require(study._digest(study._json(plan)) == PLANS[name], f"{name} 排程校验失败")
    truth, label_hashes = annotations(folder)
    per_slot = defaultdict(dict)
    choices = []
    for (slot, file), annotation in truth.items():
        require(slot in plan["slots"], f"{slot} 不属于登记局")
        per_slot[slot][file] = annotation
        if annotation["cards"]:
            choices.append((slot, file))
    chosen = random.Random(SEED + number).choice(sorted(choices))
    frames, cards = [], []
    log_hashes = {}
    sample = None
    tested = set()
    for slot, spec in plan["slots"].items():
        index, negative, log_hashes[slot] = registration(root, slot, spec, number)
        path = root / "runs" / slot
        base = dict(round=number, stage=spec["stage"], slot=slot)
        for file, target in sorted(per_slot[slot].items()):
            require(
                file in index and index[file] == target["sha256"],
                f"{slot}/{file} 未在可公开帧中登记或标注摘要不符",
            )
            require(
                target["sha256"] not in (set(TEMPLATES.values()) | set(ROUND2_FILES.values())),
                "评测截图与模板文件相同",
            )
            info = dict(**base, file=file, sha256=index[file])
            image = load(path, file, index[file])
            pred, detected = predict(image, number)
            frames.append(field_row(info, "blind", target["labels"], pred, bool(target["cards"])))
            tested.add((slot, file))
            if target["cards"]:
                cards.extend(card_rows(info, target["cards"], detected, bank))
                if chosen == (slot, file):
                    sample = draw(image, detected)
        image = load(path, negative, index[negative])
        fn = tv.practice if number == 1 else round2.practice
        info = dict(**base, file=negative, sha256=index[negative])
        frames.append(
            field_row(info, "formation", {"practice": 0}, {"practice": int(fn(image))}, False)
        )
    require(
        tested == set(truth) and sample is not None and len(set(log_hashes.values())) == 28,
        "盲标未完整覆盖或存在重复局",
    )
    summary = summarize(frames, cards)
    summary.update(
        plan=PLANS[name],
        label_files=label_hashes,
        log_hashes=log_hashes,
        sample=dict(
            seed=SEED + number,
            slot=chosen[0],
            file=chosen[1],
            sha256=truth[chosen]["sha256"],
            output=f"sample-r{number}.png",
        ),
    )
    return frames, cards, summary, sample


def rate(v):
    return f"{v:.1%}" if v is not None else "—"


def px(v):
    return f"{v:.2f}" if v is not None else "—"


def markdown(report):
    sections = [
        "# 两轮截图的视觉识别复核",
        "",
        "识别输入仅有登记截图和轮次。两轮均用 read_hud 预测费用，读不到时保留空值。"
        "首轮运行 transfer_vision.cards 和 practice，第二轮运行 round2.cardbar 和 practice。"
        "演习检测按各轮当时的控制规则执行，不使用前后帧或额外决策信息。",
        "",
        "## 战斗读数",
        "",
        "|轮次|标注局数|盲标截图|不同截图|字段正确数|字段正确率|五项全对帧数 / 五项都有标注的帧数|",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for name, s in report["rounds"].items():
        sections.append(
            f"|{name}|{s['labeled_trials']}|{s['labeled_frames']}|{s['distinct_images']}|"
            f"{s['hud_correct']}/{s['hud_values']}|{rate(s['hud_accuracy'])}|"
            f"{s['exact_hud_frames']}/{s['complete_hud_frames']}|"
        )
    sections.extend(
        [
            "",
            "|轮次|字段|可评|无标注|正确|错误|拒读|正确率|",
            "|---|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    names = dict(
        cost="费用", slots="剩余部署数", life="耐久", kills="已处理敌人数", total="敌人总数"
    )
    for name, s in report["rounds"].items():
        for k, f in s["hud_fields"].items():
            sections.append(
                f"|{name}|{names[k]}|{f['labeled']}|{f['na']}|{f['correct']}|"
                f"{f['wrong']}|{f['rejected']}|{rate(f['accuracy'])}|"
            )
    sections.extend(
        [
            "",
            "NA 表示标注者未提供读数，逐字段排除。标注有效却没有读出的字段计入分母。",
            "",
            "## 演习识别",
            "",
            "|轮次|样本来源|可评 / 不同图像|正确判为演习|漏判|正确判为非演习|误判为演习|NA|",
            "|---|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for name, s in report["rounds"].items():
        for k, key in (("盲标", "blind_practice"), ("独立编队负例", "formation_negatives")):
            f = s[key]
            sections.append(
                f"|{name}|{k}|{f['labeled']} / {f['distinct_images']}|"
                f"{f['tp']}|{f['fn']}|{f['tn']}|{f['fp']}|{f['na']}|"
            )
    sections.extend(
        [
            "",
            "每局独立取演习启动前的 formation，缺少时用 before。编队截图可能完全相同。"
            "它们仅测试非战斗场景，不能估计普通实战被误判为演习的概率。",
            "",
            "## 卡名与横向中心定位",
            "",
            "|轮次|范围|卡名命中 / 标注卡数|漏检|召回率|横向误差 ≤10 px|含漏检命中率|"
            "命中平均绝对误差 px|命中 P95 px|",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for name, s in report["rounds"].items():
        for k, key in (("全部标注", "cards"), ("已建模板", "in_bank_cards")):
            c = s[key]
            sections.append(
                f"|{name}|{k}|{c['hits']} / {c['labeled']}|{c['misses']}|"
                f"{rate(c['recall'])}|{c['centers_within_10px']}|{rate(c['localization_rate'])}|"
                f"{px(c['center_mae_on_hits'])}|{px(c['center_p95_on_hits'])}|"
            )
    sections.extend(
        [
            "",
            "同图卡名完全一致才算命中，卡面变灰仍计入。全部标注含模板未覆盖的干员。"
            "漏检保留在卡名召回和 10 像素命中率的分母中。只有卡名命中才有横坐标误差，"
            "P95 取从小到大第 ⌈0.95×命中数⌉ 项。没有对应标注的预测单列，不推算精确率。"
            "标注以 1280 像素宽画面为准，肉眼中心存在读数误差。",
            "",
            "## 随机示例",
            "",
            "从各轮有卡牌标注的截图中按局号、文件名排序，用固定种子各抽一张。"
            "青框标出读数、演习标题及暂停键区域，橙框和十字标出识别器检测到的卡面与中心。"
            "图中未用标注补画漏检卡面。",
        ]
    )
    for name, s in report["rounds"].items():
        if "sample" not in s:
            continue
        a = s["sample"]
        sections.extend(["", f"![{name} {a['slot']} {a['file']}]({a['output']})"])
        if s["outside_bank"]:
            sections.extend(["", f"{name} 里未建模板的标注干员有{'、'.join(s['outside_bank'])}。"])
    sections.extend(
        [
            "",
            "标注来自提供的 labels.csv 和 cards.csv。第一轮按标注说明由多模态助手逐张目视读取每局首张 view，"
            "第二轮取每局第三张 view，不足三张取最后一张。两轮均为模型目视标注，"
            "没有独立人工复标。第二轮部分局次此前已查看运行日志，不主张完全盲评。"
            "相同卡序和相似开局反复出现，不能把卡片数当作独立战况数。"
            "已核对排程、结果中的事件与配置摘要、"
            "事件登记截图摘要和实际 PNG。摘要能核对素材身份，不能独立证明标注时是否看过预测。"
            "两轮队伍和关卡不同，结果反映各自样本表现，不能直接归因于算法变化。",
        ]
    )
    return "\n".join(sections) + "\n"


def run(first, second, out):
    first, second, out = map(lambda p: Path(p).resolve(), (first, second, out))
    require(
        first != second
        and not out.exists()
        and not any(out.is_relative_to(p) for p in (first, second, ROOT / "runs", ROOT / "data")),
        "需要两份独立标注和一个全新输出目录",
    )
    cv2.setNumThreads(1)
    banks = references()
    frames, cards = [], []
    report = dict(
        rounds={},
        templates=TEMPLATES,
        round2_templates=ROUND2_FILES,
        center_tolerance_px=TOLERANCE,
        opencv=cv2.__version__,
    )
    samples = {}
    seen = set()
    for i, folder in enumerate((first, second), 1):
        f, c, s, image = evaluate_round(i, folder, banks[i])
        require(seen.isdisjoint(s["log_hashes"].values()), "两轮存在重复日志")
        seen.update(s["log_hashes"].values())
        frames.extend(f)
        cards.extend(c)
        report["rounds"][f"R{i}"] = s
        samples[s["sample"]["output"]] = cv2.imencode(".png", image)[1].tobytes()
    report["rounds"]["合并"] = summarize(frames, cards)
    text = markdown(report)
    report_json = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    out.mkdir(parents=True, exist_ok=False)
    for filename, records in (("frames.csv", frames), ("cards.csv", cards)):
        with (out / filename).open("x", encoding="utf-8-sig", newline="") as stream:
            w = csv.DictWriter(stream, fieldnames=list(records[0]))
            w.writeheader()
            w.writerows(records)
    for filename, data in samples.items():
        (out / filename).write_bytes(data)
    (out / "report.md").write_text(text, encoding="utf-8")
    (out / "report.json").write_text(report_json, encoding="utf-8")
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("first", type=Path, help="第一轮标注目录")
    p.add_argument("second", type=Path, help="第二轮标注目录")
    p.add_argument("out", type=Path, help="新建评测目录")
    opts = p.parse_args()
    try:
        report = run(opts.first, opts.second, opts.out)
    except (ValueError, OSError, TypeError, KeyError, IndexError, cv2.error) as exc:
        p.exit(1, f"未通过盲标评测：{exc}\n")
    print(json.dumps(report["rounds"]["合并"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
