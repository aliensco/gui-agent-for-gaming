"""第二轮 ADB 训练的只读证据复核。不会发请求、运行对局、写登记文件或访问留出局。

scan ROOT E                 核验该组四局首代训练，列出可复查决策和建议先看的帧。
review ROOT E proposal.json 逐项重建已有模型提案的上下文、计费与单行变更。
audit ROOT E                核验 advance 后的子代局票，若已冻结则独立复算胜者。
E 可换成 F。仍须通过 ark.study propose / advance / freeze 执行正式流程。
先目视检查 inspect_first 与两侧 HUD 图，有可见的排序错误才填写真实依据。
python -m ark.study propose ROOT P SLOT FRAME --reason 观察依据 --out 提案.json --ask-model
python -m ark.round2_select review ROOT E 提案.json
python -m ark.study advance ROOT E --reviewer 复核人 --spatial 提案.json
P 轴使用 --spatial，费用轴使用 --resource。同组所有通过的提案必须在一次 advance 中导入。
二代四局完成后运行 python -m ark.study freeze ROOT E，再用 audit 复算。
其中 --ask-model 会将所选图片发给模型并可能计费，本模块不执行这些命令。
"""

import argparse
from pathlib import Path

from . import study as s


def _training(root, group):
    doc = s._unlock(root / "study.json")
    s._check(doc.get("backend") == "adb" and group in ("E", "F"), "只复核 ADB 的 E/F 训练组")
    slots = {
        name: spec
        for name, spec in doc["slots"].items()
        if (spec["phase"], spec["group"]) == ("train", group)
    }
    for generation in (1, 2):
        expected = (
            {f"E{generation}-{a}{n}" for a in s.AXES for n in (0, 1)}
            if group == "E"
            else {f"F{generation}-{i}{j}" for i in (0, 1) for j in (0, 1)}
        )
        actual = {name for name, spec in slots.items() if spec["generation"] == generation}
        s._check(actual == expected, "训练局号与登记方案不一致")
    s._check(len(slots) == 8, "训练槽位不全")
    # 限定后再调用旧的计分、提案和冻结代码，避免在筛图时遍历任何留出局目录。
    doc["slots"] = slots
    for name in slots:
        path = root / "runs" / name
        s._check(path.resolve() == (root / "runs").resolve() / name, "训练目录存在重定向")
    scores = s._scores(root, doc, group, 1)
    return doc, scores


def _life_evidence(events, maximum):
    """仅检查与 ADB 复算一致的 HUD 来源，既不把失败强记为零，也不推断最终耐久。"""
    previous = image = None
    decreases = []
    rebounds = False
    for e in events:
        kind = e["event"]
        if kind == "frame":
            image = e["image"]
        if kind not in ("battle", "view", "receipt"):
            continue
        hud = e["after"] if kind == "receipt" else e["hud"]
        life = hud.get("life")
        if type(life) is not int or life < 0:
            continue
        current = dict(life=life, frame=image, t_ms=e["t_ms"])
        if previous and previous["life"] > life and maximum and life < maximum:
            decreases.append(dict(before=previous, after=current))
        if previous and previous["life"] < life:
            rebounds = True
        previous = current
    return dict(last_readable=previous, decreases=decreases, rebound_check=rebounds)


def _options(obs):
    state, board = obs["state"], obs["board"]
    result = []
    for card in state["cards"]:
        if (
            not card["available"]
            or card["cost"] is None
            or state["cost"] is None
            or card["cost"] > state["cost"]
        ):
            continue
        for d in board["directions"]:
            if (
                d["tile"] in board["legal"].get(card["name"], [])
                and d["tile"] not in state["occupied"]
            ):
                result.append(
                    dict(
                        operator=card["name"],
                        cost=card["cost"],
                        tile=d["tile"],
                        direction=d["direction"],
                    )
                )
    return result


def _entry(ctx, obs, decision, events, hud):
    trace = decision["trace"]
    frame_id, tick = ctx["frame_id"], ctx["t_ms"]
    action = decision["action"]
    receipts = [
        e
        for e in events
        if e["event"] == "receipt" and e["ok"] and e["action"] == action and e["t_ms"] >= tick
    ]
    status = "wait" if action["type"] == "wait" else "confirmed" if receipts else "unconfirmed"
    point = next((d["after"] for d in hud["decreases"] if d["after"]["t_ms"] > tick), None)
    if point is None and ctx["outcome"] == "loss":
        point = next((e for e in events if e["event"] == "failed" and e["t_ms"] > tick), None)
    options = _options(obs)
    spatial = trace["roles"]["spatial"]["answer"]
    resource = trace["roles"]["resource"]["answer"]
    axis = ctx["axis"]
    alternatives = len({tuple(c["tile"]) if axis == "P" else c["operator"] for c in options})
    # 仅用于安排目视复核顺序。未执行动作、缺乏可比选项、时序反转的帧不自动推荐。
    comparable = alternatives > 1 or (
        alternatives > 0
        and status == "wait"
        and ((axis == "E" and resource["wait"]) or (axis == "P" and not spatial["candidates"]))
    )
    return dict(
        slot=ctx["slot"],
        axis=axis,
        parent=ctx["parent"],
        observed_skill=ctx["observed_skill"],
        frame=ctx["frame"],
        frame_id=frame_id,
        frame_sha256=ctx["frame_sha256"],
        t_ms=tick,
        action=action,
        status=status,
        receipt=receipts[0]["image"] if receipts else None,
        receipt_ms=receipts[0]["t_ms"] if receipts else None,
        cost=obs["hud"]["cost"],
        payable=options,
        spatial=spatial,
        resource=resource,
        until_evidence_ms=point["t_ms"] - tick if point else None,
        shortlist=bool(
            point
            and comparable
            and status != "unconfirmed"
            and (not receipts or receipts[0]["t_ms"] <= point["t_ms"])
        ),
    )


def scan(root, group):
    """与 adb_study.eligible 共用 study._context，额外列明排除原因和已支付动作的复核线索。"""
    root = Path(root)
    doc, scores = _training(root, group)
    rows, pool = [], []
    for name, spec in doc["slots"].items():
        if spec["generation"] != 1:
            continue
        row = s._row(root, doc, name)
        events = s._timeline(s._artifact(root / "runs" / name, row["events"]))
        hud = _life_evidence(events, row["max_life"])
        summary = {
            k: row[k]
            for k in (
                "slot",
                "outcome",
                "manual",
                "life",
                "max_life",
                "stars",
                "settlement",
                "failures",
                "invalid",
            )
        }
        warnings = []
        if hud["rebound_check"]:
            warnings.append("耐久读数回升，需核图排除 OCR 错误")
        if row["outcome"] == "win" and row["stars"] == 3 and hud["decreases"]:
            warnings.append("三星与耐久下降矛盾，需排查状态识别")
        if row["invalid"]:
            warnings.append("存在失效动作，需核对是否影响后续战局")
        summary.update(hud=hud, decisions=[], blocked=None, warnings=warnings)
        rows.append(summary)
        observed = {e["frame_id"]: e for e in events if e["event"] == "observation"}
        for e in events:
            if e["event"] != "decision" or e["trace"]["calls"] <= 0:
                continue
            for axis in (spec["axis"],) if spec["axis"] else s.AXES:
                try:
                    _, context = s._context(root, doc, axis, name, e["image"], "仅检查训练证据资格")
                except ValueError as exc:
                    summary["blocked"] = str(exc)
                    continue
                item = _entry(context, observed[context["frame_id"]], e, events, hud)
                if warnings:
                    item["shortlist"] = False
                summary["decisions"].append(item)
                if item["shortlist"]:
                    pool.append(item)
        if not summary["decisions"] and not summary["blocked"]:
            summary["blocked"] = "没有提交给模型的有效决策帧"
    pool.sort(
        key=lambda x: (
            x["observed_skill"] != x["parent"],
            x["until_evidence_ms"],
            x["slot"],
            x["frame_id"],
            x["axis"],
        )
    )
    priority = None
    if pool:
        first = pool[0]
        priority = {k: first[k] for k in ("slot", "axis", "frame", "parent", "observed_skill")}
        priority["options"] = s.CHOICES[first["axis"]]
        priority["review_question"] = (
            "对照截图中的敌人、已有阻挡与可选落点，是否存在可覆盖实际缺口的另一处落点？"
            if first["axis"] == "P"
            else "对照可支付卡片、预留和等待决定，是否有能及时填补可见缺口的另一种支付顺序？"
        )
    return dict(
        group=group,
        parents={a: s._top(scores, a) for a in s.AXES},
        rows=rows,
        eligible_count=sum(len(x["decisions"]) for x in rows),
        inspect_first=priority,
        advanced=(root / f"{group}-next.json").exists(),
        guidance="排序只提示先看哪一帧。核对原图、耐久和回执，排除识别误差、过期和执行问题。无真实策略失误则保留两版。",
    )


def _review(root, doc, group, proposal):
    ctx = proposal["context"]
    axis = ctx["axis"]
    spec = doc["slots"].get(ctx["slot"])
    s._check(
        spec and spec["generation"] == 1 and ctx["group"] == group and axis in s.AXES,
        "不能跨组、跨代或借用留出证据",
    )
    child, text = s._child(root, doc, group, axis, proposal)
    original = doc["skills"][ctx["parent"]]
    before = next(line for line in original.splitlines() if line.startswith("- 排序　"))
    after = next(line for line in text.splitlines() if line.startswith("- 排序　"))
    s._check(before != after, "排序规则没有发生变化")
    return dict(
        axis=axis,
        slot=ctx["slot"],
        frame=ctx["frame"],
        observed_skill=ctx["observed_skill"],
        parent=ctx["parent"],
        child=child,
        before=before,
        after=after,
        finding=ctx["finding"],
        answer=proposal["answer"],
        usage=proposal["usage"],
        child_sha256=s._digest(text),
        advance_flag="--spatial" if axis == "P" else "--resource",
    ), text


def review(root, group, proposal):
    root = Path(root)
    doc, _ = _training(root, group)
    s._check(not (root / f"{group}-next.json").exists(), "该组已换代，使用 audit 复查")
    info, _ = _review(root, doc, group, proposal)
    info["guidance"] = (
        "仅通过结构和证据校验。复核改动与本局因果、队伍能力和地图可行性后，再将同一文件交给 advance。"
    )
    return info


def audit(root, group):
    """复建换代候选和真正的二代入场局票，区分入场、完成评测与最终胜出。"""
    root = Path(root)
    doc, scores = _training(root, group)
    change = s._unlock(root / f"{group}-next.json")
    proposals = change["proposals"]
    s._check(
        change["scores"] == scores and change["reviewer"].strip() and set(proposals) <= set(s.AXES),
        "换代记录、排名或复核人有误",
    )
    children, candidates, changes = {}, {}, []
    for axis in s.AXES:
        parent = s._top(scores, axis)
        other = next(k for k in doc["skills"] if k.startswith(axis) and k != parent)
        if axis in proposals:
            info, text = _review(root, doc, group, proposals[axis])
            other = info["child"]
            children[other] = text
            changes.append(info)
        candidates[axis] = [parent, other]
    s._check(
        change["children"] == children and change["candidates"] == candidates,
        "换代内容与复核提案不符",
    )
    tickets = {}
    for name, spec in doc["slots"].items():
        if spec["generation"] == 2:
            ticket = s._ticket(root, doc, name)
            tickets[name] = [ticket["p_id"], ticket["e_id"]]
    frozen = None
    path = root / f"{group}-frozen.json"
    if path.exists():
        frozen = s._unlock(path)
        s._check(frozen == s._freeze_data(root, doc, group), "冻结复算失败")
    for item in changes:
        item["scheduled"] = [k for k, ids in tickets.items() if item["child"] in ids]
        s._check(len(item["scheduled"]) == (1 if group == "E" else 2), "子代评测次数不符")
        item["won"] = (item["child"] in frozen["winners"]) if frozen else None
    return dict(
        group=group,
        reviewer=change["reviewer"],
        changes=changes,
        scheduled=tickets,
        frozen_winners=frozen["winners"] if frozen else None,
    )


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="mode", required=True)
    for action in ("scan", "review", "audit"):
        arg = commands.add_parser(action)
        arg.add_argument("root", type=Path)
        arg.add_argument("group", choices=("E", "F"))
        if action == "review":
            arg.add_argument("proposal", type=Path)
    args = parser.parse_args()
    try:
        if args.mode == "review":
            path = args.proposal.resolve()
            s._check(
                path.suffix == ".json" and not path.is_relative_to((args.root / "runs").resolve()),
                "复核文件须在实战证据目录外",
            )
            result = review(args.root, args.group, s._read(path))
        else:
            result = (scan if args.mode == "scan" else audit)(args.root, args.group)
        print(s._json(result))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.exit(1, f"训练证据未通过复核。{exc}\n")


if __name__ == "__main__":
    main()
