"""同编队演习的成功记忆。只生成供模型复核的建议，不向游戏发送动作。"""

from hashlib import sha256
from pathlib import Path

from .spatial_review import options


def has_three_stars(folder, events):
    """复核两张独立登记的结算帧。调用端还须校验同编队、模型、来源和完整战斗回执。"""
    if (
        not events
        or events[-1]["event"] != "usage"
        or any(
            r["event"] in ("abort", "failed", "input_stop", "timeout", "guard_stop") for r in events
        )
    ):
        return False
    return has_result_pair(folder, events)


def has_result_pair(folder, events):
    from ark.transfer_report import star_pixels

    scores = [r for r in events if r["event"] == "frame" and r["image"].endswith("-settlement.png")]
    if len(scores) != 2 or scores[0]["image"] == scores[1]["image"]:
        return False
    for r in scores:
        path = Path(folder) / r["image"]
        if (
            path.name != r["image"]
            or path.is_symlink()
            or not path.is_file()
            or sha256(path.read_bytes()).hexdigest() != r["sha256"]
            or star_pixels(path)["visible"] != 3
        ):
            return False
    return True


def line(events):
    """保留已确认落地的人、位置、方向以及当时状态，忽略请求、拖动失败和等待。"""
    steps = []
    for row in events:
        if row["event"] != "receipt" or row.get("ok") is not True:
            continue
        act, seen = row["action"], row["before"]
        if act["type"] != "deploy":
            continue
        steps.append(
            dict(
                operator=act["operator"],
                tile=act["tile"],
                direction=act["direction"],
                slots=seen["slots"],
                life=seen["life"],
                kills=seen["kills"],
                cost=seen["cost"],
            )
        )
    return steps


def signature(step):
    return step["operator"], tuple(step["tile"]), step["direction"]


def suggest(steps, confirmed, ctx, slots):
    """不跳过顺序和状态不符的步骤。当前局面偏离后，交还给正常决策。"""
    n = len(confirmed)
    if n >= len(steps) or any(signature(a) != signature(b) for a, b in zip(confirmed, steps)):
        return
    ref = steps[n]
    state = ctx["state"]
    if not slots or slots != ref["slots"] or not state["life"] or state["life"] != ref["life"]:
        return
    name, tile, face = signature(ref)
    if (tile, face) not in options(ctx, name):
        return
    card = next((c for c in state["cards"] if c["name"] == name), None)
    if not card or type(card["cost"]) is not int or type(state["cost"]) is not int:
        return
    gap = max(0, card["cost"] - state["cost"])
    if bool(card["available"]) != (gap == 0):
        return
    return dict(
        number=n + 1,
        operator=name,
        tile=list(tile),
        direction=face,
        need=gap,
        previous_kills=ref["kills"],
        previous_cost=ref["cost"],
    )


def prompt(hint):
    if not hint:
        return ""
    name = hint["operator"]
    action = (
        f"当前差{hint['need']}费，仅可用wait_for点名等费" if hint["need"] else "本帧已亮且费用足够"
    )
    return (
        f"本队在这关已有核验过的三星演习，已落地顺序仍匹配。上次第{hint['number']}手是"
        f"{name}放{hint['tile']}朝{hint['direction']}，当时击杀{hint['previous_kills']}，"
        f"费用{hint['previous_cost']}。{action}。当前局势相符时优先沿用，"
        "击杀和费用仅供比较，不必等到相同数字。出现新威胁可改用自己的判断。"
    )


def outline(steps, profiles, gear, selected, legal):
    """换队时只显示本队同技能或匿名职责，不向模型泄漏禁用名单。"""
    rows = []
    for s in steps:
        n = s["operator"]
        role = profiles[n]
        match = n if selected.get(n) == gear[n] else None
        tile = s["tile"]
        if not any(tile in legal.get(op, []) for op in selected):
            continue
        rows.append([s["kills"], role, match, tile, s["direction"]])
    return rows


def transfer_prompt(rows):
    if not rows:
        return ""
    import json

    return (
        "这是本账号此前自主三星的另一支队伍的实落顺序，已过滤当前队伍不能使用的地块。"
        "每条为[当时击杀,分支,本队仍能用的同技能人选或空,坐标,朝向]。"
        + json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
        + "。优先重现这套分路和动作先后，缺人时自己找能承担同类任务的替代。"
        "以当前亮卡、费用、地块、输出范围和敌情为准，必要时等费或改变顺序。"
    )


def reconsider(hint, move, wait_for):
    """若模型首答和本队三星下一手冲突，只在当前原图上请求一次明确复核。"""
    if not hint:
        return
    if hint["need"]:
        if move is None and wait_for == hint["operator"]:
            return
        proposal = f"点名等费，wait_for 填{hint['operator']}，move=null"
    else:
        if move and signature(hint) == signature(move):
            return
        proposal = f"部署{hint['operator']}，精确坐标{hint['tile']}，方向{hint['direction']}"
    return (
        f"刚才首答与本队已验证三星的第{hint['number']}步不一致。"
        f"请重看同一原图。若没有新威胁，优先原样执行这一步，{proposal}。"
        "坐标相同也要检查方向。若当前局面确需改变，请明确原因后自主选择。"
    )
