"""Export the exact archived Skill texts and single-clause edits without modifying either study."""

import argparse
import csv
import json
from pathlib import Path

from . import study
from .pilot import must
from .transfer_report import sha


def ranking(text):
    rows = [x for x in text.splitlines() if x.startswith("- 排序")]
    must(len(rows) == 1, "未找到唯一排序规则")
    return rows[0].split("　", 1)[1]


def derive():
    paths = {}
    changes = []
    ranks = []
    for cohort in ("formal28", "round2c"):
        root = Path("runs") / cohort
        doc = study._unlock(root / "study.json")
        for key, body in doc["skills"].items():
            paths[f"{cohort}/initial/{key}/SKILL.md"] = body
        for g in "EF":
            nxt = study._unlock(root / (g + "-next.json"))
            final = study._unlock(root / (g + "-frozen.json"))
            all_skills = doc["skills"] | nxt["children"]
            for key in final["winners"]:
                text = all_skills[key]
                must(
                    text == final["skills"][key] and study._digest(text) == final["hashes"][key],
                    "冻结文本哈希与来源不同",
                )
                paths[f"{cohort}/{g}/{key}/SKILL.md"] = text
            for axis, item in nxt["proposals"].items():
                parent, child = nxt["candidates"][axis]
                context = item["context"]
                snap = root / "runs" / context["slot"] / context["frame"]
                must(
                    parent == context["parent"] and sha(snap) == context["frame_sha256"],
                    "父代或失败帧未绑定",
                )
                prior, new = all_skills[parent], all_skills[child]
                must(
                    sum(
                        1
                        for s, t in zip(prior.splitlines(), new.splitlines(), strict=True)
                        if s.startswith("- ") and s != t
                    )
                    == 1
                    and ranking(prior) != ranking(new),
                    "存在额外条款变化",
                )
                paths[f"{cohort}/{g}/{child}/SKILL.md"] = new
                changes.append(
                    dict(
                        cohort=cohort,
                        group=g,
                        axis=axis,
                        parent=parent,
                        child=child,
                        slot=context["slot"],
                        image=context["frame"],
                        time_ms=context["t_ms"],
                        before=ranking(prior),
                        after=ranking(new),
                        model_rationale=item["answer"]["reason"],
                        source_sha256=context["frame_sha256"],
                        skill_sha256=study._digest(new),
                        selected=child in final["winners"],
                    )
                )
            for gen, data in enumerate((nxt, final), 1):
                for key, record in data["scores"]["candidates"].items():
                    ranks.append(
                        dict(
                            cohort=cohort,
                            group=g,
                            generation=gen,
                            candidate=key,
                            matches="/".join(record["runs"]),
                            place=record["place"],
                            win_rate=record["win_rate"],
                            life_ratio=record["life_ratio"],
                            kill_ratio=record["kill_ratio"],
                            invalid=record["invalid"],
                            tie=record["tied"],
                            metrics="/".join(record["metrics"]),
                            score=json.dumps(record["key"]),
                            frozen=gen == 2 and key in final["winners"],
                        )
                    )
    return paths, changes, ranks


def export(dest):
    paths, changes, ranks = derive()
    dest.mkdir(exist_ok=False, parents=True)
    for name, text in paths.items():
        path = dest / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(text.encode("utf-8"))
        must(sha(path) == study._digest(text), "导出时发生换行或编码变化")
    for filename, records in (("rules.csv", changes), ("scores.csv", ranks)):
        with (dest / filename).open("x", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(records[0]))
            writer.writeheader()
            writer.writerows(records)
    lines = [
        "# 从训练失败到冻结规则",
        "",
        "E 表示分别优化，F 表示交叉配对。P 为位置角色，规则名里的 E 为费用角色。"
        "两个 initial 目录存放实际登记的起始规则。每轮各组的子目录存放新生及冻结文本，"
        "是否入选以 scores.csv 的 frozen 和原始冻结文件为准。",
        "",
        "首轮未触发单条改写。第二轮从完整训练局选择证据，模型在限定修改集合内提出变更。"
        "只有排序条款进入新规则，提案理由单独保存在 rules.csv。四条规则来自三个不同的失败局。",
        "",
        "|组|父代 → 新规则|训练依据|原排序条款|变更后的排序条款|入选|",
        "|---|---|---|---|---|---|",
    ]
    for r in changes:
        lines.append(
            "|{group}|{parent} → {child}|{slot} / {image}|{before}|{after}|{selected}|".format(**r)
        )
    lines += [
        "",
        "读取候选分数时以 metrics 指明的实际共同字段为准。缺失的耐久或击杀进度不能当作零。"
        "每一代 E 组的每个候选各计一局，F 组的每个候选和两个不同搭档各计一局。"
        "同一局对两个角色的评价有贡献，不能按两场独立游戏计算。",
        "",
        "原始提案中关于具体路向的判断要以截图为准。例如 E1-P1 的 038 帧之后选择了上路，"
        "下路防线仍需补位。不能把模型给出的解释当作对漏怪原因的独立验证。",
    ]
    (dest / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(paths), len(changes), len(ranks)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, default=Path("runs/lineage"))
    print(export(cli.parse_args().out))
