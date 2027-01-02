"""从已结束的演习提取前期失守证据。空位回升也可能由撤退造成，不能据此推断死因。"""

import json


def evidence(events):
    start = None
    deployed = []
    loss = vacancy = None
    last = None
    for row in events:
        if row["event"] == "receipt" and row.get("ok") and row["action"]["type"] == "deploy":
            a = row["action"]
            deployed.append([a["operator"], a["tile"], a["direction"]])
            continue
        if row["event"] != "view":
            continue
        h = row["hud"]
        if not all(type(h.get(k)) is int for k in ("life", "kills", "total", "slots")):
            continue
        if not start:
            start = last = h
        if h["total"] != start["total"] or h["kills"] < last["kills"] or h["life"] > last["life"]:
            continue
        if h["kills"] > start["total"] // 4:
            break
        if not loss and h["life"] < start["life"]:
            loss = [h["kills"], len(deployed)]
        if not vacancy and h["slots"] > last["slots"]:
            vacancy = [h["kills"], len(deployed)]
        if loss and vacancy:
            break
        last = h
    if not loss and not vacancy:
        return
    n = max(r[1] for r in (loss, vacancy) if r)
    return dict(开局实落=deployed[:n], 首次掉耐久=loss, 首次空位回升=vacancy)


def prompt(note):
    if not note:
        return ""
    msg = (
        "同队上一次开局记录。两项时间都写成[已击杀,已落地人数]，缺值不作推断。"
        + json.dumps(note, ensure_ascii=False, separators=(",", ":"))
        + "。"
    )
    if note["首次空位回升"]:
        msg += (
            "上次前段就出现空位回升，可能有人过早离场。评估把持续治疗或自愈承伤提到原来出问题之前，"
            "让先锋和主挡尽早进入治疗范围。必要时舍弃先攒高费输出或重复产费的建议。"
        )
    if note["首次掉耐久"]:
        msg += (
            "上次很早就掉耐久。优先先后守住尚无实挡的门口，让低费能挡的干员兼顾产费和接敌，"
            "开旗时不能算阻挡。请据当前画面调整前几手，别等上次的漏点出现再行动。"
        )
    return msg


def gaps(note, lanes, allies, blocks, ctx, done):
    """用上次首次掉耐久前实际能下的人数，检查当前是否来得及分路。"""
    loss = note.get("首次掉耐久")
    if not loss or done > loss[1] + 1:
        return
    guarded = {
        tuple(a["tile"]) for a in allies if a.get("visible") and blocks.get(a["operator"], 0) > 0
    }
    free = {tuple(d["tile"]) for d in ctx["directions"]} - {
        tuple(t) for t in ctx["state"]["occupied"]
    }
    cards = ctx["state"]["cards"]
    holes = []
    for door, road in lanes.items():
        if not road or guarded.intersection(road[:3]):
            continue
        bids = []
        for c in cards:
            name = c["name"]
            if not blocks.get(name, 0) or type(c["cost"]) is not int:
                continue
            tile = next(
                (t for t in road[:3] if t in free and list(t) in ctx["legal"].get(name, [])), None
            )
            if tile:
                bids.append([c["cost"], name, list(tile), blocks[name]])
        if bids:
            holes.append([list(door), sorted(bids)[:3]])
    if holes:
        return dict(上次首损前能下几人=loss[1], 已下=done, 缺口及备选=holes)


def urgency(info):
    if not info:
        return ""
    return (
        "按上次首损前实落手数重排优先级。样例地面线尚无可见常态实挡的蓝门及备选"
        "[费用,人,可拦格,常态挡数]："
        + json.dumps(info, ensure_ascii=False, separators=(",", ":"))
        + "。若照常开局来不及分路，应优先用能接敌的产费先锋和有自愈的前排分别守住不同路，"
        "尽快接治疗，避免只为产费开旗或先攒高费爆发错过时限。未知通路仍看画面。"
    )


def reconsider(info, move, wait_for):
    """在上次首损前的手数快耗尽时，指出当前动作遗漏的地面缺口，保留改判权。"""
    if not info:
        return
    holes = info["缺口及备选"]
    if len(holes) < info["上次首损前能下几人"] - info["已下"]:
        return
    for _, choices in holes:
        for _, name, tile, _ in choices:
            if move and (move["operator"], move["tile"]) == (name, tile) or wait_for == name:
                return
    return (
        "上次首损前剩余的部署手数已不多于空路数。刚才的提案没有直接接住这些路线。"
        "请再看一次前排是否会来不及，费用不足时可以点名等直接能拦路的干员。"
        "若提前治疗、产费或输出更能守住，可说明理由保留原案。"
    )
