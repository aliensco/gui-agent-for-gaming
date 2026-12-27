"""Recompute the numerical exhibits from machine-readable evidence, using the standard library.

This is a table check, not another image labelling pass or a video decoder. It also runs
in the compact edition without the private frames and without loading an API client.
"""

import argparse
import csv
import hashlib
import json
from collections import Counter
from math import comb
from pathlib import Path
from statistics import mean, median, quantiles

ROOT = Path(__file__).resolve().parents[1] / "runs"
GROUPS = {
    "formal28": 28,
    "round2c": 28,
    "fixed6": 6,
    "guide9": 9,
    "repair3": 3,
    "edge3": 3,
    "lanes3": 3,
}
OUT = ROOT / "paper-check"


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8-sig"))


def rows(name):
    with (ROOT / name).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def exact_two_sided(a, b, c, d):
    """Fisher test for two independent rows at fixed margins, with tied masses included."""
    need(all(type(v) is int and v >= 0 for v in (a, b, c, d)), "列联表计数无效")
    n, m, wins = a + b, c + d, a + c
    need(n > 0 and m > 0, "必须同时有两组尝试")
    weights = [comb(n, x) * comb(m, wins - x) for x in range(max(0, wins - m), min(n, wins) + 1)]
    here = comb(n, a) * comb(m, c)
    return sum(x for x in weights if x <= here) / sum(weights)


def p95(values):
    return quantiles(values, n=100, method="inclusive")[94] if len(values) > 1 else values[0]


def vision(frames):
    result = {}
    distinct = set()
    # Repeated formation negatives test the scene classifier, not the HUD.
    early = [r for r in rows("vision56/frames.csv") if r["hud_sheet"] == "True"]
    later = rows("hud-followup/predictions.csv")
    cards = rows("vision56/cards.csv")
    for key, cohort, labels, suffix, name in [
        ("首轮", "formal28", [r for r in early if r["round"] == "1"], "_truth", "file"),
        ("第二轮", "round2c", [r for r in early if r["round"] == "2"], "_truth", "file"),
        ("第二轮中后段", "round2c", later, "", "image"),
    ]:
        matches = []
        for e in labels:
            tag = (cohort, e["slot"], e[name])
            need(
                frames[tag] == e["sha256"] and e["sha256"] not in distinct,
                f"读数帧重复或错误 {tag}",
            )
            distinct.add(e["sha256"])
            for k in ("cost", "slots", "life", "kills", "total"):
                if e[k + suffix] != "":
                    matches.append(e[k + suffix] == e[k + "_pred"])
        r = result[key] = dict(frames=len(labels), fields=len(matches), correct=sum(matches))
        if labels is later:
            continue
        selected = [c for c in cards if c["round"] == labels[0]["round"]]
        for c in selected:
            need(frames[cohort, c["slot"], c["file"]] == c["sha256"], "卡片帧对应关系错误")
        errors = [
            abs(float(c["pred_x"]) - float(c["truth_x"])) for c in selected if c["status"] == "hit"
        ]
        r.update(
            cards=len(selected),
            hits=len(errors),
            avg_px=round(mean(errors), 2),
            p95_px=round(p95(errors), 2),
        )
    return result


def coordinates(frames):
    data = rows("ark-coordinates/coordinates.csv")
    results = {}
    for group in ("formal28", "round2c"):
        group_rows = [r for r in data if r["round"] == group]
        selected = [r for r in group_rows if r["selector"]]
        for r in selected:
            need(frames[group, r["slot"], r["selector"]] == r["selector_sha256"], "选向帧绑定错误")
        values = [float(r["offset_px"]) for r in selected if r["offset_px"]]
        results[group] = dict(
            authorized=len(group_rows),
            selector=len(selected),
            measured=len(values),
            within=sum(v <= 32 for v in values),
            median_px=round(median(values), 2),
            p95_px=round(p95(values), 2),
            confirmed=sum(r["confirmed"] == "True" for r in group_rows),
        )
    return results


def episode_data():
    frames, records, logs = {}, {}, set()
    for group, count in GROUPS.items():
        registered = read(f"{group}/study.json")["data"]["slots"]
        need(len(registered) == count, group)
        for slot in registered:
            directory = ROOT / group / "runs" / slot
            r = read(directory / "result.json")
            log = (directory / "events.jsonl").read_bytes()
            digest = hashlib.sha256(log).hexdigest()
            need(digest == r["events_sha256"] and digest not in logs, "重复或变更的原始记录")
            logs.add(digest)
            events = [json.loads(line) for line in log.splitlines()]
            for e in events:
                if e["event"] == "frame":
                    frames[group, slot, e["image"]] = e["sha256"]
            good = [e for e in events if e["event"] == "receipt" and e["ok"]]
            need(r["confirmed"] == len(good) and r["started"] and r["slot"] == slot, slot)
            need(r["outcome"] != "win" or not r["manual"], "干预局计胜")
            need(r["stage"] == registered[slot]["stage"], "登记关卡不同")
            if r["stage"] == "2-2" and group in ("guide9", "fixed6"):
                start = next(e["t_ms"] for e in events if e["event"] == "battle")
                need(len(good) == 8 and good[0]["action"]["operator"] == "讯使", slot)
                need(good[2]["action"]["operator"] == "夜莺", slot)
                r["milestones"] = [(good[j]["t_ms"] - start) / 1000 for j in (0, 2, 7)]
            records[group, slot] = r
    return frames, records


def aggregate(items):
    return {
        "n": len(items),
        "win": sum(x["outcome"] == "win" for x in items),
        "three": sum(x["stars"] == 3 for x in items),
        "loss": sum(x["outcome"] == "loss" for x in items),
        "interrupted": sum(x["outcome"] == "interrupted" for x in items),
        **{
            k: sum(x[k] for x in items) for k in ["actions", "confirmed", "calls", "cost_micro_cny"]
        },
    }


def paired(frames):
    p = "skill-pairs"
    first, second = [
        read(name)["data"]["cases"] for name in (p + "/pairs.json", p + "/repeat/pairs.json")
    ]
    need(second == [{**c, "order": c["order"][::-1]} for c in first], "反序询问不一致")
    counts, waits, total_cost = Counter(), {k: [] for k in ("C1", "D1", "C2", "D2")}, 0
    for c in first:
        actions = []
        for i, prefix in enumerate(("", "repeat/"), 1):
            for mode in "CD":
                r = read(f"{p}/{prefix}responses/{c['id']}-{mode}.json")
                tr = r["trace"]
                need(tr["image_sha256"] == frames["guide9", c["slot"], c["image"]], c["id"])
                need(tr["context_sha256"] == c["context_sha256"], c["id"])
                counts["calls"] += tr["calls"]
                total_cost += tr["cost_micro_cny"]
                actions.append(r["action"])
                if (r["action"] or {}).get("type") == "wait":
                    waits[mode + str(i)].append(c["id"])
        if None in actions:
            counts["incomplete"] += 1
            continue
        a, b, u, v = actions
        counts["valid"] += 1
        counts["first_change"] += a != b
        counts["repeat_change"] += u != v
        counts["stable_change"] += a != b and a == u and b == v
        counts["stable_same"] += a == b == u == v
        counts["c_noise"] += a != u
        counts["d_noise"] += b != v
    summary = read(p + "/repeat/summary.json")["all"]
    need(all(counts[k] == v for k, v in summary.items() if k != "n"), "四答统计错误")
    return dict(counts, wait_ids=waits, cost_micro_cny=total_cost)


def pose(frames):
    entries = rows("pressure-audit/pose-classifier/predictions.csv")
    for r in entries:
        need(frames[r["cohort"], r["slot"], r["image"]] == r["sha256"], "局部识别帧绑定错误")
    return {
        m: sum(r["present"] == r[m] for r in entries)
        for m in ("normal", "mirror", "time_only", "hog")
    } | {"samples": len(entries)}


def directions():
    """Check every direction dispatch against its recorded video, then count the reads."""
    protocol = read("arrow-audit/frozen.json")["protocol"]
    for mod, sha in protocol["sha256"].items():
        content = Path(__file__).with_name(mod + ".py").read_bytes()
        need(hashlib.sha256(content).hexdigest() == sha, "选向复测代码变化")
    actions = {}
    for run, stem in [
        ("fixed6", "fixed-22"),
        ("fixed6", "fixed-24"),
        ("edge3", "edge-24"),
        ("guide9", "guide-31"),
        ("lanes3", "lane-31"),
    ]:
        kind = "transfer" if stem.endswith("-31") else "development"
        need(stem in protocol[kind], "选向分组变化")
        for i in (1, 2, 3):
            slot = f"{stem}-{i}"
            folder = f"{run}/runs/{slot}"
            video = read(folder + "/video.json")
            source = (ROOT / folder / "events.jsonl").read_bytes()
            need(hashlib.sha256(source).hexdigest() == video["events_sha256"], "视频与事件不符")
            n, start, request = 0, None, None
            for line in source.splitlines():
                e = json.loads(line)
                if e["event"] == "recording":
                    start = e["t_ms"]
                if e["event"] == "authorized":
                    n += 1
                    request = e["action"]
                if e["event"] == "dispatch" and e["reason"].startswith("direction-"):
                    need((slot, n) not in actions, "本次复核要求每次选向只发送一条指令")
                    need(e["reason"] == "direction-" + request["direction"], "触控与指令不符")
                    actions[slot, n] = (
                        kind,
                        request["operator"],
                        request["tile"],
                        request["direction"],
                        e["t_ms"] - start,
                        video["clips"][0]["sha256"],
                    )
    results = read("arrow-audit/shape/pairs.json")
    summary = {}
    for r in results:
        key = r["slot"], r["step"]
        need(
            actions.pop(key, None)
            == (
                r["group"],
                r["operator"],
                r["tile"],
                r["requested"],
                r["sent_ms"],
                r["video_sha256"],
            ),
            "指令与视频测量不匹配",
        )
        for m in ("pilot", "shape", "early"):
            stamp = r[m + "_ms"]
            need((stamp is not None) == (r[m] in {"up", "right", "down", "left"}), "读数缺少时间")
            if stamp is not None:
                low, high = protocol["early_ms" if m == "early" else "positive_ms"]
                need(low <= stamp - r["sent_ms"] <= high, "测量超出时间窗")
        if r["shape_ms"] is not None:
            expected = f"{r['slot']}-{r['step']:02}.jpg"
            need(
                r["crop"] == expected and (ROOT / "arrow-audit/shape" / expected).is_file(),
                "缺失箭头图",
            )
    need(not actions, "遗漏选向指令")
    for k in ("development", "transfer"):
        group = [r for r in results if r["group"] == k]
        metrics = {"sent": len(group)}
        for m in ("pilot", "shape", "early"):
            metrics[m + "_read"] = sum(r[m + "_ms"] is not None for r in group)
            if m != "early":
                metrics[m + "_agree"] = sum(r[m] == r["requested"] for r in group)
        summary[k] = metrics
    need(summary == read("arrow-audit/shape/summary.json"), "选向复测表不符")
    return summary


def derive():
    from . import hud_quality

    frames, all_games = episode_data()
    games, named, milestones, primary = {}, {}, {}, {}
    for group in GROUPS:
        cohort = [r for (g, _), r in all_games.items() if g == group]
        games[group] = aggregate(cohort)
        if group in ("formal28", "round2c"):
            for generation in (1, 2):
                train = [
                    r for r in cohort if r["phase"] == "train" and r["generation"] == generation
                ]
                need(len(train) == 8, "训练局缺失")
                named[f"{group}/train{generation}"] = aggregate(train)
            matrix = []
            for side in "EF":
                held = [r for r in cohort if r["phase"] == "test" and r["group"] == side]
                need(
                    len(held) == 3 and len({(r["p_hash"], r["e_hash"]) for r in held}) == 1,
                    "冻结失败",
                )
                x = named[f"{group}/test-{side}"] = aggregate(held)
                matrix.extend([x["win"], x["n"] - x["win"]])
            primary[group] = dict(E_F=matrix, two_sided_p=exact_two_sided(*matrix))
        else:
            for stage in sorted({r["stage"] for r in cohort}):
                sample = [r for r in cohort if r["stage"] == stage]
                named[group + "/" + stage] = aggregate(sample)
                if stage == "2-2":
                    milestones[group] = [
                        median(col) for col in zip(*(r["milestones"] for r in sample), strict=True)
                    ]
    pair = paired(frames)
    mutation = rows("lineage/rules.csv")
    for row in mutation:
        need(
            frames[row["cohort"], row["slot"], row["image"]] == row["source_sha256"],
            "变异依据帧变更",
        )
    cost = sum(
        read("round2c-revisions/" + s + ".json")["usage"]["cost_micro_cny"]
        for s in ("E-P", "E-E", "F-P", "F-E")
    )
    return {
        "cohorts": games,
        "by_group": named,
        "held_out": primary,
        "2-2_seconds": milestones,
        "paired": pair,
        "mutation": {
            "proposals": len(mutation),
            "sources": sorted({r["slot"] for r in mutation}),
            "micro_cny": cost,
        },
        "F2_life": {
            k: all_games["round2c", k]["life"] for k in ("F2-00", "F2-01", "F2-10", "F2-11")
        },
        "vision": vision(frames),
        "geometry": coordinates(frames),
        "classifier": pose(frames),
        "directions": directions(),
        "sensitivity": {"baseline": hud_quality.check(), "normalized": hud_quality.check(True)},
    }


def check():
    data = derive()
    need(data == read("paper-check/tables.json"), "原始材料与提交时的表格结果不一致")
    return data


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, help="写入新的复算目录，默认只读复核随包快照")
    args = cli.parse_args()
    if args.out is None:
        report = check()
    else:
        report = derive()
        args.out.mkdir(parents=True, exist_ok=False)
        (args.out / "tables.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print(json.dumps(report, ensure_ascii=False, indent=2))
