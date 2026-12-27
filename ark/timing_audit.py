"""Rebuild wall-clock delays and the earliest confirmed deployments from public logs."""

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
from statistics import median, quantiles

from . import study
from .pilot import must
from .transfer_report import sha

COHORTS = {
    "formal28": 28,
    "round2c": 28,
    "fixed6": 6,
    "guide9": 9,
    "repair3": 3,
    "edge3": 3,
    "lanes3": 3,
}
LABELS = {
    "capture": "观察截图与传输",
    "vision": "读图与候选生成",
    "model": "整批模型往返",
    "guard": "决策至发出拖放",
    "drag": "拖放手势",
    "face": "选向手势",
    "feedback": "选向返回至首次回执",
    "loop": "本次观察开始至确认",
    "first": "进入战斗至首人确认",
    "third": "进入战斗至第三人确认",
}


def measure(events):
    samples = []
    battle = pending = direction = start = choice = None
    successful = 0
    frames = {}

    def add(kind, delay, idx, frame=""):
        if delay is not None:
            must(type(delay) in (int, float) and delay >= 0, "异常耗时")
            samples.append(dict(metric=kind, ms=delay, event_line=idx, image=frame))

    for idx, e in enumerate(events, 1):
        k, t = e["event"], e["t_ms"]
        if k == "battle" and battle is None:
            battle = t
        elif k == "frame" and e["image"].endswith("-view.png"):
            frames[e["image"]] = (t, e["capture_ms"])
            add("capture", e["capture_ms"], idx, e["image"])
        elif k in {"observation", "fixed_step", "decision"}:
            fname = e["image"]
            at, capture = frames[fname]
            if k != "decision":
                add("vision", t - at, idx, fname)
                start = at - capture
            if k == "decision":
                trace = e["trace"]
                if trace.get("calls"):
                    add("model", trace.get("elapsed_ms"), idx, fname)
            if k in {"decision", "fixed_step"}:
                choice = t
        elif k == "dispatch" and e["kind"] == "swipe":
            why = e["reason"]
            if why.startswith("place-"):
                if choice is not None:
                    add("guard", t - choice, idx, e["frame"])
                direction = None
            pending = e
        elif k == "returned" and e["kind"] == "swipe" and pending:
            must(pending["reason"] == e["reason"], "手势不匹配")
            why = e["reason"]
            if why.startswith("place-"):
                add("drag", t - pending["t_ms"], idx, pending["frame"])
            if why.startswith("direction-"):
                add("face", t - pending["t_ms"], idx, pending["frame"])
                direction = t
            pending = None
        elif k == "receipt":
            if direction is not None:
                add("feedback", t - direction, idx, e["image"])
                direction = None
            if e["ok"]:
                successful += 1
                must(battle is not None, "缺失战斗开始时间")
                if successful in {1, 3}:
                    add("first" if successful == 1 else "third", t - battle, idx, e["image"])
                if start is not None:
                    add("loop", t - start, idx, e["image"])
                choice = start = None
    return samples, successful


def summary(values):
    if not values:
        return dict(n=0, p50_ms=None, p95_ms=None)
    p95 = values[0] if len(values) == 1 else quantiles(values, n=100, method="inclusive")[94]
    return dict(n=len(values), p50_ms=median(values), p95_ms=round(p95, 2))


def save(file, rows):
    with file.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def run(base, out):
    all_rows = []
    data = defaultdict(list)
    for name, count in COHORTS.items():
        folder = base / name
        slots = study._unlock(folder / "study.json")["slots"]
        must(len(slots) == count, "局数变化")
        for slot in slots:
            f = folder / "runs" / slot
            record = study._read(f / "result.json")
            path = f / "events.jsonl"
            must(record["events_sha256"] == sha(path) and record["slot"] == slot, "日志不符")
            rows, ok = measure(study._timeline(path))
            must(ok == record["confirmed"], f"{name}/{slot} 落地次数有误")
            for r in rows:
                all_rows.append(dict(study=name, slot=slot, stage=record["stage"], **r))
                data[name, r["metric"]].append(r["ms"])
    out.mkdir(exist_ok=False, parents=True)
    save(out / "samples.csv", all_rows)
    groups = [dict(study=c, metric=m, **summary(data[c, m])) for c in COHORTS for m in LABELS]
    save(out / "summary.csv", groups)
    (out / "summary.json").write_text(json.dumps(groups, indent=2), encoding="utf-8")
    lines = [
        "# 从截图到落地的耗时",
        "",
        "每项依其对应事件独立计数，单位毫秒。用包含端点的线性插值计算 P95。"
        "样本数为零时留空。只使用日志单调时钟，未使用录像帧率。"
        "samples.csv 中 event_line 是 events.jsonl 的行号，从 1 起。",
        "",
        "|环节|第一轮|第二轮|固定脚本|攻略补充|风险复测|选向复测|三路复测|",
        "|---|" + "---:|" * len(COHORTS),
    ]
    for m, label in LABELS.items():
        cells = [label]
        for c in COHORTS:
            result = summary(data[c, m])
            cells.append(
                "{p50_ms:.0f} / {p95_ms:.0f} ({n})".format(**result) if result["n"] else "—"
            )
        lines.append("|" + "|".join(cells) + "|")
        must(lines[-1].count("|") == lines[4].count("|"), "耗时表列数与组数不同")
    lines.extend(
        [
            "",
            "各格为 P50 / P95（观测数）。观察截图包含 ADB 传输、前台检查、转换与 PNG 落盘。"
            "原日志没有独立网络传输时钟。视觉统计只含形成 observation 或 fixed_step 的帧，"
            "固定脚本的该项含下一步检查。模型以 trace.elapsed_ms 为准，双角色并发只计一次，"
            "未另计本地等待或从单次规划读取下一条动作。",
            "",
            "动作保护阶段含重读画面和检查。手势按同一命令的 dispatch 与 returned 计。"
            "反馈截至选向后的首条回执，包括未通过者。闭环时长从形成该动作的观察帧开始采集，"
            "至落地回查通过，含同一次选向重试。首人及第三人耗时从首次 battle 事件算起。"
            "各环节分母不同，不能相加得到闭环分位数。因超时未完成的动作不填零。",
        ]
    )
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(all_rows)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--base", type=Path, default=Path("runs"))
    cli.add_argument("--out", type=Path, default=Path("runs/latency"))
    opt = cli.parse_args()
    print(run(opt.base, opt.out))
