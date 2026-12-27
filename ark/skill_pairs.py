"""Frozen same-frame comparison of identical tools with and without two Skill texts.
No device access. Only the explicit 'ask' command contacts DeepSeek.
"""

import argparse
import csv
import hashlib
import json
import random
from collections import Counter
from pathlib import Path

from . import adb_study as adb
from . import field_guide as guide
from . import formal, study
from .brain import Brain, BrainError, _Board, _State
from .cloud import client_for
from .pilot import must
from .transfer_report import sha

ROOT = Path("runs/skill-pairs")
SEED = 2026
LIMIT = 5


def cases():
    """Only observations BEFORE actions. No outcome labels, future actions or later images."""
    doc = guide.schedule()
    rng = random.Random(SEED)
    for slot, spec in doc["slots"].items():
        folder = guide.ROOT / "runs" / slot
        row = guide.derive(folder, spec, doc)
        must(row == study._read(folder / "result.json"), "补充组结果有变动")
        history = []
        sampled = set()
        for e in study._timeline(folder / "events.jsonl"):
            if e["event"] == "receipt" and e["ok"]:
                history.append(
                    {k: e["action"][k] for k in ("frame_id", "operator", "tile", "direction")}
                )
            if e["event"] != "observation" or len(history) >= LIMIT or len(history) in sampled:
                continue
            path = study._artifact(folder, e["image"], ".png")
            must(
                path.name.endswith("-view.png") and sha(path) == e["board"]["frame_sha256"],
                "只能提交经过绑定的演习观察帧",
            )
            sampled.add(len(history))
            order = list("CD")
            rng.shuffle(order)
            context = dict(
                frame_id=e["frame_id"],
                state=_State.model_validate(e["state"]).model_dump(),
                recent_confirmed=history[-3:],
                **_Board.model_validate(e["board"]).model_dump(exclude_unset=True),
            )
            digest = hashlib.sha256(json.dumps(context, ensure_ascii=False).encode()).hexdigest()
            ident = f"{slot}-{len(history) + 1}"
            yield dict(
                id=ident,
                stage=spec["stage"],
                slot=slot,
                order=order,
                step=len(history) + 1,
                image=e["image"],
                history=history[-3:],
                observation=e,
                context_sha256=digest,
            )


def plan():
    return dict(
        design="paired-guide-v1",
        seed=SEED,
        limit=LIMIT,
        model="deepseek-flash",
        skills=[study._digest(t) for t in guide.texts()],
        cases=list(cases()),
    )


def initialize():
    data = plan()
    must(0 < len(data["cases"]) <= 9 * LIMIT and not ROOT.exists(), "没有配对材料或已登记")
    (ROOT / "responses").mkdir(parents=True)
    study._lock(ROOT / "pairs.json", data)
    return len(data["cases"])


def check(doc, case, condition, result):
    must(result["id"] == case["id"] and result["condition"] == condition, "配对身份错误")
    obs = case["observation"]
    tr = result["trace"]
    must(tr["context_sha256"] == case["context_sha256"], "两条件上下文不一致")
    ticket = dict(group=condition, model=doc["model"], p_hash=None, e_hash=None)
    if condition == "D":
        ticket["p_hash"], ticket["e_hash"] = doc["skills"]
    must(tr["calls"] == 2, "缺少双角色请求")
    adb._trace(tr, obs, ticket, tr["ok"])
    if tr["ok"]:
        must(tr["action"] == result["action"] == adb._joint_action(obs, tr), "提案复算不一致")
    else:
        must(result["action"] is None, "错误响应不能产生动作")


def run(key):
    doc = study._unlock(ROOT / "pairs.json")
    must(doc == plan(), "预先登记的截图或规则已变化")
    ask_cases(key, doc, ROOT)


def ask_cases(key, doc, destination):
    """Run one sealed block. Resuming never asks again for a saved answer."""
    client = client_for(key, 15)
    for i, c in enumerate(doc["cases"], 1):
        for condition in c["order"]:
            output = destination / "responses" / (c["id"] + "-" + condition + ".json")
            if output.exists():
                check(doc, c, condition, study._read(output))
                continue
            must(not (ROOT / "STOP").exists() and not (destination / "STOP").exists(), "已暂停")
            obs = c["observation"]
            image = guide.ROOT / "runs" / c["slot"] / c["image"]
            engine = Brain(
                condition,
                *(guide.texts() if condition == "D" else ("", "")),
                max_calls=2,
                timeout=15,
                client=client,
            )
            engine._history = list(c["history"])
            try:
                action, trace = engine.decide(image, obs["frame_id"], obs["state"], obs["board"])
            except BrainError as exc:
                if not exc.trace.get("calls"):
                    raise
                action, trace = None, exc.trace
            ans = dict(id=c["id"], condition=condition, action=action, trace=trace)
            formal.write(output, ans)
            check(doc, c, condition, ans)
            print(
                i,
                condition,
                c["id"],
                (action or {}).get("operator", "等待" if action else "错误"),
                flush=True,
            )


def utility(action, c):
    """Describe the reply, never treat a heuristic or a wait as a victory."""
    if not action:
        return "错误"
    if action["type"] == "wait":
        return "等待"
    return action["operator"] + "(" + ",".join(map(str, action["tile"])) + ")" + action["direction"]


def summarize(doc):
    records = []
    for c in doc["cases"]:
        obs = c["observation"]
        available = [card["name"] for card in obs["state"]["cards"] if card["available"]]
        row = dict(
            id=c["id"],
            stage=c["stage"],
            slot=c["slot"],
            step=c["step"],
            cost=obs["state"]["cost"],
            cards="、".join(available),
            image=c["image"],
            image_sha256=obs["board"]["frame_sha256"],
            context_sha256=c["context_sha256"],
            order="".join(c["order"]),
        )
        for mode in "CD":
            res = study._read(ROOT / "responses" / (c["id"] + "-" + mode + ".json"))
            check(doc, c, mode, res)
            a = res["action"]
            row[mode] = utility(a, c)
            row[mode + "_type"] = a["type"] if a else "error"
            row[mode + "_name"] = (a or {}).get("operator")
            row[mode + "_micro"] = res["trace"]["cost_micro_cny"]
            row[mode + "_ms"] = res["trace"].get("elapsed_ms")
        row["changed"] = row["C"] != row["D"]
        records.append(row)
    summary = {}
    for stage in ("all", *guide.STAGES):
        rows = [r for r in records if r["stage"] == stage or stage == "all"]
        valid = [r for r in rows if "error" not in {r[k + "_type"] for k in "CD"}]
        joint = [r for r in valid if r["C_type"] == r["D_type"] == "deploy"]
        stats = dict(
            n=len(rows),
            valid=len(valid),
            changed=sum(r["changed"] for r in valid),
            operator=sum(r["C_name"] != r["D_name"] for r in joint),
            tile_only=sum(r["C_name"] == r["D_name"] and r["changed"] for r in joint),
            timing=sum(r["C_type"] != r["D_type"] for r in valid),
        )
        for mode in "CD":
            counts = Counter(r[mode + "_type"] for r in rows)
            stats[mode] = dict(
                deploy=counts["deploy"],
                wait=counts["wait"],
                error=counts["error"],
                micro=sum(r[mode + "_micro"] for r in rows),
                calls=len(rows) * 2,
            )
        must(
            stats["changed"] == stats["operator"] + stats["tile_only"] + stats["timing"],
            "分类不互斥",
        )
        summary[stage] = stats
    return records, summary


def report(write):
    doc = study._unlock(ROOT / "pairs.json")
    must(doc == plan(), "原始观测与配对计划不符")
    rows, summary = summarize(doc)
    if write:
        formal.write(ROOT / "summary.json", summary)
        with (ROOT / "pairs.csv").open("x", encoding="utf-8-sig", newline="") as stream:
            out = csv.DictWriter(stream, fieldnames=list(rows[0]))
            out.writeheader()
            out.writerows(rows)
        md = [
            "# 同帧配对实验",
            "",
            "C 未加载补充规则，D 同时加载空间与费用规则。两者使用相同模型、画面、历史和工具输出。每个条件分别向两个角色请求一次，不向游戏发送操作。",
            "取攻略补充组每局在第 1 至 5 次部署前的第一次有效观察。同一部署计数下的后续重试不重复抽取。每对以种子 2026 打乱调用顺序，模型服务本身仍有随机性。选帧依赖攻略组走过的状态，不代表所有可达局面。",
            "",
            "|关卡|配对|双方有效|决策变化|换干员|同人换位或方向|部署与等待互换|",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
        for stage, values in summary.items():
            md.append(
                "|"
                + ("合计" if stage == "all" else stage)
                + "|"
                + "|".join(
                    str(values[k])
                    for k in ("n", "valid", "changed", "operator", "tile_only", "timing")
                )
                + "|"
            )
        md.extend(
            [
                "",
                "以上是决策敏感性，不将建议部署当作实际落地，也不由单帧推断胜率。",
                "",
                "局号、截图和输入摘要见 pairs.csv，完整上下文见 pairs.json。两个角色各自的原始结构化回复与调用回执见 responses。",
            ]
        )
        (ROOT / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    else:
        must(summary == study._read(ROOT / "summary.json"), "配对统计不一致")
    return summary


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    q = p.add_subparsers(dest="mode", required=True)
    q.add_parser("init")
    r = q.add_parser("ask")
    r.add_argument("--key-file", type=Path, required=True)
    q.add_parser("report")
    q.add_parser("verify")
    opt = p.parse_args()
    if opt.mode == "init":
        print(initialize())
    elif opt.mode == "ask":
        run(opt.key_file)
    else:
        print(json.dumps(report(opt.mode == "report"), ensure_ascii=False, indent=2))
