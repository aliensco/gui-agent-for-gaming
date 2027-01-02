"""只为并排的蓝门列出各自的正面拦截格。不能把折返到相邻门的一条路径算成多个已守点。"""

import json


def fronts(doors, ground):
    """从相邻门的法向寻找直线地面，不把不连通的格子、转向途中高台或共享格算进来。"""
    doors = set(doors)
    result = {}
    for x, y in sorted(doors):
        neighbours = {(a - x, b - y) for a, b in doors if abs(a - x) + abs(b - y) == 1}
        axes = {(abs(b), abs(a)) for a, b in neighbours}
        if len(axes) != 1:
            continue
        dx, dy = axes.pop()
        candidates = []
        for sign in (1, -1):
            cells = []
            for i in range(1, 4):
                point = x + i * dx * sign, y + i * dy * sign
                if point not in ground or point in doors:
                    break
                cells.append(point)
            if cells:
                candidates.append(cells)
        if len(candidates) == 1:
            result[(x, y)] = candidates[0]
    return {
        door: [t for t in cells if sum(t in c for c in result.values()) == 1]
        for door, cells in result.items()
    }


def audit(lanes, allies, blocks, ctx):
    active = {
        tuple(a["tile"]): a["operator"]
        for a in allies
        if a.get("visible") and blocks.get(a["operator"], 0) > 0
    }
    free = {tuple(d["tile"]) for d in ctx["directions"]} - {
        tuple(t) for t in ctx["state"]["occupied"]
    }
    report = []
    for door, cells in lanes.items():
        held = [active[t] for t in cells if t in active]
        empty = []
        if not held:
            for card in ctx["state"]["cards"]:
                n = card["name"]
                if not blocks.get(n) or type(card["cost"]) is not int:
                    continue
                if not card["available"] and card["cost"] <= ctx["state"]["cost"]:
                    continue
                t = next(
                    (p for p in cells if p in free and list(p) in ctx["legal"].get(n, ())), None
                )
                if t:
                    empty.append([card["cost"], n, list(t), blocks[n]])
        if cells:
            report.append([list(door), held, sorted(empty)[:3]])
    return report


def prompt(rows):
    if not rows:
        return ""
    return (
        "并排蓝门逐路核对。表为[门，正面可见常态阻挡，候选[总费,人,格,挡数]]。"
        + json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
        + "。一人只算一路，开旗挡零。注意连续几手都在同一路的风险，优先让能挡的先锋与前排分路，"
        "可为另一空路等费。静态直线不代表敌人一定这样走，若选择高台，核实是否能兼顾缺口。"
    )
