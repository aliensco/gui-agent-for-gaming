"""交叉回放已取得的双角色答复。复算仲裁结果，不调用游戏或模型。"""

import csv
import json
from collections import Counter
from pathlib import Path

from . import adb_study, skill_pairs, study
from .pilot import must

ROOT = Path("runs/role-swap")
CELLS = ("CC", "DC", "CD", "DD")


def options(obs):
    """Count distinct affordable operator/tile pairs after the execution constraints."""
    state, board = obs["state"], obs["board"]
    allowed = {tuple(d["tile"]) for d in board["directions"]}
    return sorted(
        {
            (card["name"], *tile)
            for card in state["cards"]
            if card["available"]
            and card.get("cost") is not None
            and state["cost"] is not None
            and card["cost"] <= state["cost"]
            for tile in board["legal"].get(card["name"], [])
            if tile not in state["occupied"] and tuple(tile) in allowed
        }
    )


def label(actions):
    a, p, e, b = [actions[k] for k in CELLS]
    if a == b:
        return "同结果且交叉不变" if p == a and e == a else "同结果但交叉变化"
    if p == b and e == b:
        return "任一侧单换即可"
    if p == b:
        return "只换空间可复现"
    if e == b:
        return "只换费用可复现"
    return "两侧单换均未复现"


def mix(obs, responses):
    available = options(obs)
    if not all(responses[m]["trace"]["ok"] for m in "CD"):
        return dict(category="未成对", options=available, cells={})
    table = {}
    for k in CELLS:
        tr = dict(
            roles={
                role: responses[mode]["trace"]["roles"][role]
                for role, mode in zip(("spatial", "resource"), k, strict=True)
            }
        )
        act = adb_study._joint_action(obs, tr)
        if k[0] == k[1]:
            must(act == responses[k[0]]["action"], "原条件仲裁不一致")
        if act["type"] == "deploy":
            must((act["operator"], *act["tile"]) in available, "交叉动作在候选外")
        table[k] = act
    return dict(category=label(table), options=available, cells=table)


def derive():
    doc = study._unlock(skill_pairs.ROOT / "pairs.json")
    results = []
    for case in doc["cases"]:
        replies = {}
        for mode in "CD":
            path = skill_pairs.ROOT / "responses" / (case["id"] + "-" + mode + ".json")
            replies[mode] = study._read(path)
            skill_pairs.check(doc, case, mode, replies[mode])
        results.append(
            dict(
                id=case["id"],
                stage=case["stage"],
                slot=case["slot"],
                step=case["step"],
                image=case["image"],
                **mix(case["observation"], replies),
            )
        )
    return results


def statistics(rows):
    valid = [r for r in rows if r["cells"]]
    groups = {}
    for name in ("全部", "仅1个可行部署", "至少2个可行部署", "2-2", "3-1", "2-4"):
        if name == "全部":
            subset = valid
        elif name == "仅1个可行部署":
            subset = [r for r in valid if len(r["options"]) == 1]
        elif name == "至少2个可行部署":
            subset = [r for r in valid if len(r["options"]) > 1]
        else:
            subset = [r for r in valid if r["stage"] == name]
        groups[name] = dict(
            n=len(subset),
            changed=sum(r["cells"]["CC"] != r["cells"]["DD"] for r in subset),
            categories=dict(Counter(r["category"] for r in subset)),
        )
    return dict(n=len(rows), valid=len(valid), groups=groups)


def run(verify=False):
    data = derive()
    summary = statistics(data)
    if verify:
        must(json.loads(json.dumps(data)) == study._read(ROOT / "actions.json"), "交叉复算数据不符")
        must(summary == study._read(ROOT / "summary.json"), "交叉统计不符")
        return summary
    ROOT.mkdir(exist_ok=False, parents=True)
    for name, values in {"actions": data, "summary": summary}.items():
        (ROOT / (name + ".json")).write_text(
            json.dumps(values, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    with (ROOT / "actions.csv").open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["id", "stage", "step", "image", "n_options", "category", *CELLS])
        for r in data:
            writer.writerow(
                [
                    r["id"],
                    r["stage"],
                    r["step"],
                    r["image"],
                    len(r["options"]),
                    r["category"],
                    *[skill_pairs.utility(r["cells"][k], r) if r["cells"] else "" for k in CELLS],
                ]
            )
    lines = [
        "# 哪一侧回答会改变仲裁结果",
        "",
        "空间角色仅接收空间规则，费用角色仅接收费用规则。两者同时读取同一份公开状态，分别返回候选格位和干员优先级。"
        "同帧复询已分别取得两个原始条件下的回答，因此可以只换其中一侧，用同一套合法性与费用仲裁重新计算动作。",
        "",
        "|首字母为空间，第二个字母为费用|回答来源|",
        "|---|---|",
        "|CC|两边均取未加载补充规则的回复|",
        "|DC|仅将空间答复替换为 D 的回复|",
        "|CD|仅将费用答复替换为 D 的回复|",
        "|DD|两边均取加载补充规则的回复|",
        "",
        "两条对角线必须与原始调用完全一致，任一条件无效则保留该例但不交叉。"
        "动作相同要求等待状态、干员、格位和朝向一致。可行部署数是进入模型前已经满足卡面、费用、未占用、"
        "候选格与朝向限制的干员和格位组合数，不含等待。只有一个候选时仍可选择等待。",
        "",
        "|范围|有效对|动作变化|仅空间复现|仅费用复现|任一侧可复现|两侧单换均未复现|相同但交叉变化|",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, g in summary["groups"].items():
        counts = g["categories"]
        keys = [
            "只换空间可复现",
            "只换费用可复现",
            "任一侧单换即可",
            "两侧单换均未复现",
            "同结果但交叉变化",
        ]
        lines.append(
            "|"
            + "|".join(map(str, [name, g["n"], g["changed"], *[counts.get(k, 0) for k in keys]]))
            + "|"
        )
    lines += [
        "",
        "这里的复现指交叉后的动作等于 DD。中间两个格子是对已有回复作离线交换，"
        "没有新请求或新演习。一个条件一次采样，模型随机性、可选空间和取样历史均会影响差异。"
        "该分解只说明记录中的哪一侧回答足以改变仲裁，无法证明哪条规则提高了胜率。",
        "",
        "从 actions.csv 取 id，查看 ../skill-pairs/responses 中的两份原始回复。"
        "actions.json 列出每个可行组合和四个动作。运行 python -m ark.role_swap --verify 可只读复算。",
    ]
    (ROOT / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    print(run(parser.parse_args().verify))
