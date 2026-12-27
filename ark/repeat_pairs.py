"""Repeat both Skill conditions in reverse order on the same frozen observations.

Only 'ask' sends requests. No screen capture or device input occurs here.
"""

import argparse
import csv
from pathlib import Path

from . import formal, study
from . import skill_pairs as pairs
from .pilot import must

ROOT = pairs.ROOT / "repeat"


def reversed_plan(original):
    return {
        **original,
        "design": "paired-guide-reversed-v1",
        "cases": [{**c, "order": list(reversed(c["order"]))} for c in original["cases"]],
    }


def plan():
    first = study._unlock(pairs.ROOT / "pairs.json")
    must(first == pairs.plan(), "首次登记材料不一致")
    return reversed_plan(first)


def sealed():
    doc = study._unlock(ROOT / "pairs.json")
    must(doc == plan(), "反序复问材料不一致")
    return doc


def initialize():
    doc = plan()
    must(not ROOT.exists() and not list((pairs.ROOT / "responses").glob("*.json")), "须先登记两轮")
    (ROOT / "responses").mkdir(parents=True)
    study._lock(ROOT / "pairs.json", doc)
    return len(doc["cases"])


def contrast(c1, d1, c2, d2):
    """Simple categorical disagreement, no ordering or success score."""
    if None in (c1, d1, c2, d2):
        return {"valid": False}
    return {
        "valid": True,
        "first_change": c1 != d1,
        "repeat_change": c2 != d2,
        "c_noise": c1 != c2,
        "d_noise": d1 != d2,
        "stable_change": c1 == c2 and d1 == d2 and c1 != d1,
        "stable_same": c1 == c2 == d1 == d2,
    }


def assess(doc, c):
    row = dict(id=c["id"], stage=c["stage"], step=c["step"], slot=c["slot"])
    labels = []
    for i, root in enumerate([pairs.ROOT, ROOT], 1):
        for mode in "CD":
            answer = study._read(root / "responses" / (c["id"] + "-" + mode + ".json"))
            pairs.check(doc, c, mode, answer)
            act = answer["action"]
            label = pairs.utility(act, c)
            row[mode + str(i)] = label
            labels.append(label if act else None)
    row.update(contrast(*labels))
    return row


def totals(rows):
    valid = [r for r in rows if r["valid"]]
    keys = ("first_change", "repeat_change", "c_noise", "d_noise", "stable_change", "stable_same")
    return dict(n=len(rows), valid=len(valid), **{k: sum(r[k] for r in valid) for k in keys})


def report(write):
    doc = sealed()
    rows = [assess(doc, c) for c in doc["cases"]]
    out = {
        k: totals([r for r in rows if k == "all" or r["stage"] == k])
        for k in ("all", *pairs.guide.STAGES)
    }
    if write:
        formal.write(ROOT / "summary.json", out)
        with (ROOT / "pairs.csv").open("x", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
            w.writeheader()
            w.writerows(rows)
        md = [
            "# 重复询问能否复现差异",
            "",
            "两个区块在首次询问前登记。第二次对同一帧反转 C 与 D 的先后次序。四次均使用相同图片、局面和确认历史，分别新建模型上下文。C 没有额外文本，D 有两份攻略规则。两者均沿用基础提示和硬性限制。",
            "",
            "|关卡|总数|四答有效|首次 C/D 异|反序 C/D 异|C 自身变|D 自身变|稳定差异|四次一致|",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for k, v in out.items():
            md.append("|" + "|".join(map(str, [k, *v.values()])) + "|")
        md += [
            "",
            "动作按等待、干员、格位与朝向判等。稳定差异要求 C 两次一致，D 两次一致，并且二者不同。出现任意失败回复的帧从所有差异计数中剔除，原始回复保留。一次对照中的变化可能只是模型波动。每个条件重复两次仍不足以估计长期稳定性，且同局各帧有关联，不能当成独立游戏胜负。",
            "",
            "参见 [四列逐帧对照](pairs.csv) 和 [首次询问](../report.md)。",
        ]
        (ROOT / "README.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    else:
        must(out == study._read(ROOT / "summary.json"), "重复对照统计不一致")
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    ask = commands.add_parser("ask")
    ask.add_argument("--key-file", type=Path, required=True)
    commands.add_parser("report")
    commands.add_parser("verify")
    opt = parser.parse_args()
    if opt.command == "init":
        print(initialize())
    elif opt.command == "ask":
        frozen = sealed()
        pairs.summarize(frozen)
        pairs.ask_cases(opt.key_file, frozen, ROOT)
    else:
        print(report(opt.command == "report"))
