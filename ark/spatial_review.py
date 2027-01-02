"""复核已选的落点与保护目标。这里不负责猜出怪时间、实际路线或技能效果。"""

VECTORS = {"right": (1, 0), "up": (0, -1), "left": (-1, 0), "down": (0, 1)}


def options(ctx, name):
    occupied = {tuple(t) for t in ctx["state"]["occupied"]}
    legal = {tuple(t) for t in ctx["legal"].get(name, [])} - occupied
    return [
        (tuple(d["tile"]), d["direction"])
        for d in ctx["directions"]
        if tuple(d["tile"]) in legal and d["direction"] in VECTORS
    ]


def footprint(position, shape):
    (x, y), face = position
    dx, dy = VECTORS[face]
    return {(x + dx * u - dy * v, y + dy * u + dx * v) for u, v in shape}


def covers(position, shape, targets):
    return targets & footprint(position, shape)


def check_proposal(ctx, move, intent, gate, approaches, allies, *, medic=False):
    """只对有明确保护对象、常态射程完全落空且存在替代解的提案给出一次复核依据。"""
    if not move:
        return
    name = move["operator"]
    shape = ctx.get("ranges", {}).get(name)
    if not shape:
        return
    pick = (tuple(move["tile"]), move["direction"])
    choices = options(ctx, name)
    if pick not in choices:
        return
    if medic and intent == "protect":
        targets = {tuple(a["tile"]) for a in allies if a.get("visible")}
        what = "当前可见友军"
    elif not medic and intent in ("damage", "control") and gate is not None:
        targets = {tuple(p) for p in approaches.get(tuple(gate), ())}
        what = f"蓝门{list(gate)}前的样例通道"
    else:
        return
    if not targets or covers(pick, shape, targets):
        return
    candidates = []
    for pos in choices:
        hit = covers(pos, shape, targets)
        if hit:
            candidates.append((pos[0] != pick[0], -len(hit), pos, sorted(hit)))
    if not candidates:
        return
    _, _, (tile, face), hit = min(candidates)
    return dict(
        operator=name,
        target=what,
        proposed=[list(pick[0]), pick[1]],
        alternative=[list(tile), face],
        covered=[list(p) for p in hit],
    )


def question(report):
    return (
        f"空间复核。{report['operator']}在{report['proposed']}的常态范围没有覆盖"
        f"{report['target']}。本帧{report['alternative']}可覆盖{report['covered']}。"
        "请核实一次。可改落点、朝向或换人。若计划提前截击、利用技能或等待后续友军，可以说明理由并保留原案。"
    )


def score(zone, allies, tile, direction, shape):
    area = footprint((tile, direction), shape)
    return dict(
        格=tile,
        朝向=direction,
        触及门前路线=[list(door) for door, cells in zone.items() if cells & area],
        覆盖门前格数=len(area & set().union(*zone.values())),
        覆盖可见友军=[
            a["operator"] for a in allies if a.get("visible") and tuple(a["tile"]) in area
        ],
    )


def compare(state, board, zones, targets, medics):
    rows = {}
    for c in state["cards"]:
        n = c["name"]
        shape = board["ranges"].get(n)
        if not shape or not c["available"] or c["cost"] is None or c["cost"] > state["cost"]:
            continue
        protection = n in medics
        choices = []
        for action in board["directions"]:
            tile = action["tile"]
            if tile not in board["legal"].get(n, ()) or tile in state["occupied"]:
                continue
            item = score(zones, targets, tile, action["direction"], shape)
            friends = len(item["覆盖可见友军"])
            value = (friends,) if protection else (len(item["触及门前路线"]), item["覆盖门前格数"])
            if any(value):
                choices.append((value, item))
        if choices:
            rows[n] = [item for _, item in sorted(choices, key=lambda v: v[0], reverse=True)[:2]]
    return dict(
        说明="按常态射程比较。输出看样例路线入门前三格，保护和医疗看可见友军。静态可能覆盖不等于实际命中、能治疗或能阻挡。方向按格坐标，蓝门本身不算交火格。其余合法朝向仍可选。",
        候选=rows,
    )
