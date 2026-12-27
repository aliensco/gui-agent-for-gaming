"""Compare the dispatched placement sequences in the frozen holdout, ignoring timing."""

import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path


def sequence(events):
    pending = None
    moves = []
    for event in events:
        if event["event"] == "authorized":
            pending = event["action"]
        if event["event"] != "dispatch" or not event["reason"].startswith("place-"):
            continue
        if pending is None or event["reason"] != "place-" + pending["operator"]:
            raise ValueError("位置操作与批准动作不匹配")
        x, y = pending["tile"]
        moves.append((pending["operator"], x, y, pending["direction"]))
        pending = None
    return tuple(moves)


def timing(events):
    first_battle = next((e["t_ms"] for e in events if e["event"] == "battle"), None)
    readings = []
    receipts = []
    for event in events:
        if event["event"] == "receipt" and event["ok"]:
            receipts.append(event["t_ms"])
        if event["event"] in {"view", "battle", "receipt"}:
            hud = event.get("after") or event.get("hud") or {}
            if hud.get("life") is not None:
                readings.append((event["t_ms"], hud["life"]))
    first_drop = next((t for t, v in readings if v < readings[0][1]), None)

    def relative(t):
        return None if t is None or first_battle is None else round((t - first_battle) / 1000, 3)

    return [relative(receipts[i] if len(receipts) > i else None) for i in range(2)] + [
        relative(first_drop)
    ]


def compare(root, report, out):
    root, report, out = Path(root), Path(report), Path(out)
    data = json.loads(report.read_text(encoding="utf8"))
    if not data["primary"]["ready"]:
        raise ValueError("留出测试尚未结束")
    entries = [r for r in data["episodes"] if r["phase"] == "test"]
    if Counter(r["group"] for r in entries) != {"E": 3, "F": 3}:
        raise ValueError("测试局号不完整")
    rows = []
    ids = {}
    for r in entries:
        slot = r["slot"]
        if Path(slot).name != slot or not slot.startswith("test-"):
            raise ValueError("局号无效")
        raw = (root / "runs" / slot / "events.jsonl").read_bytes()
        if hashlib.sha256(raw).hexdigest() != r["events_sha256"]:
            raise ValueError("事件摘要不符")
        events = [json.loads(x) for x in raw.decode().splitlines()]
        moves = sequence(events)
        key = ids.setdefault(moves, len(ids) + 1)
        path = " → ".join(f"{op}({x},{y}) {d}" for op, x, y, d in moves)
        rows.append(
            [
                slot,
                r["group"],
                key,
                path,
                len(moves),
                r["confirmed"],
                r["calls"],
                r["stars"],
                *timing(events),
            ]
        )
    with out.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "局号",
                "组别",
                "序列编号",
                "派发次序（干员、格位、方向）",
                "派发",
                "程序确认",
                "调用",
                "星级",
                "首次确认距识别战场秒",
                "第二次确认距识别战场秒",
                "首次读到耐久下降距识别战场秒",
            ]
        )
        writer.writerows(rows)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("stats", type=Path)
    options = parser.parse_args()
    for row in compare(
        options.root, options.stats / "report.json", options.stats / "holdout-actions.csv"
    ):
        print(*row)
