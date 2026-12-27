"""Independent 3-1 engineering follow-up. No changes to the earlier transfer results.

Keep the two guide texts, squad, speed and budget. Generate role constraints
from the three blue exits, rotating the high tiles across lanes.
"""

import argparse
import contextlib
from pathlib import Path
from unittest.mock import patch

from . import field_guide as guide
from . import formal, round2, study, transfer
from .pilot import must
from .round2 import maps

ROOT = Path("runs/lanes3")
PRIVATE = Path("data/lanes3-private")
STAGE = "3-1"
SLOTS = {f"lane-31-{i}": STAGE for i in range(1, 4)}
BASE_PROFILE = guide.profile
BASE_PLAN = guide.plan
BASE_CONFIG = guide.config
PROTOCOL = "post-hoc-three-lanes-v1"
GROUND = [(6, 2, "left"), (6, 3, "left"), (7, 3, "left"), (7, 4, "left"), (5, 4, "left")]
HIGH = [(3, 2, "down"), (4, 4, "up"), (5, 2, "down"), (6, 4, "up"), (7, 2, "down")]
FRONT = [(6, 2), (7, 3), (7, 4)]
ARCHERS = {"克洛丝", "能天使"}


def crossing(field, stage):
    exits = {y for _, y in maps.MAPS[stage][1]}
    return sum(any(v == row and 3 <= u <= 7 for u, v in field) for row in exits)


def narrow(snap, stage, im, deployed):
    if not snap:
        return None
    hud, state, board = snap
    previous = {a["operator"] for a in deployed}
    observed = [
        a for a in deployed if maps.locate(stage, im, a["tile"], a["operator"] in round2.HIGH)
    ]
    lost = hud["slots"] > 8 - len(deployed)
    live = observed if lost else deployed
    ranged = [a for a in live if a["operator"] in ARCHERS]
    blocked = {a["tile"][1] for a in live if a["operator"] not in round2.HIGH}
    desired = {y for x, y in maps.MAPS[stage][1]}
    gaps = desired - blocked
    allowed = board["legal"]
    plan = {}

    def give(names, choices):
        for name in sorted(names):
            candidates = [list(xy) for xy in choices if list(xy) in allowed.get(name, [])]
            if candidates:
                plan[name] = candidates

    if not deployed:
        give({"讯使"}, [(7, 3)])
        intent = "先封中路，使狙击能同时支援两翼。"
    elif len(ranged) < 2 and ARCHERS - previous:
        # Offer two shooting slots to rank, both facing across the traffic.
        for who in sorted(ARCHERS - previous):
            positions = [
                s[:2]
                for s in HIGH
                if s[:2] in ((5, 2), (6, 4))
                and crossing(guide.footprint(s, who), stage) == len(desired)
            ]
            give({who}, positions)
        intent = "三路同时进攻，先组成两片横向覆盖。射手在草丛高台，优先把主力放在靠近蓝门的一侧。"
    elif "夜莺" not in previous:
        give({"夜莺"}, [(7, 2)])
        intent = "在预留格及时部署医疗，覆盖中路与两个外侧阻挡位。"
    elif gaps:
        give(round2.BLOCK, [t for t in FRONT if t[1] in gaps])
        if not plan:
            give(round2.BLOCK, [s[:2] for s in GROUND if s[1] in gaps])
        intent = "优先为缺口补重装或近卫，迷彩敌人需要地面阻挡。"
    elif not previous.intersection({"艾雅法拉", "炎熔"}):
        give({"艾雅法拉", "炎熔"}, [(3, 2), (4, 4)])
        intent = "三个出口均有阻挡后补法术输出，清理积压敌人。"
    else:
        give(round2.BLOCK, [s[:2] for s in GROUND])
        if not plan:
            give(round2.ELIGIBLE - round2.HIGH, [s[:2] for s in GROUND])
        intent = "优先补充中路近战输出或第二道阻挡。"
    board["legal"] = plan
    state["cards"] = [c for c in state["cards"] if c["name"] in plan]
    board["description"] = (
        board["description"].split(" 优先封路")[0]
        + f" 三个蓝门所在行{sorted(desired)}。可见友方{[(a['operator'], a['tile']) for a in observed]}，余位提示减员{lost}。"
        f"仍需地面阻挡的行{sorted(gaps)}。{intent} 合法候选已经按缺口、跨路射程和医疗位置筛选。"
        "按实图确定可付费的候选及优先级，只有一个候选时仍可等待。给定朝向不可更改。"
    )
    return guide.enrich(snap, stage, im, deployed)


def scene(stage, im, deployed, digest):
    return narrow(round2.original_scene(stage, im, deployed, digest), stage, im, deployed)


def plan():
    doc = BASE_PLAN()
    doc["protocol"] = PROTOCOL
    return doc


def config(stage):
    cfg = BASE_CONFIG(stage)
    cfg.update(opening=PROTOCOL, lane_guard=True, purpose="3-1 原补充组后的跨路线与阻挡复测")
    return cfg


@contextlib.contextmanager
def profile():
    must(all(maps.TERRAIN[STAGE][y][x] == "." for x, y, d in GROUND), "地面候选有误")
    must(all(maps.TERRAIN[STAGE][y][x] == "G" for x, y, d in HIGH), "高台候选有误")
    must(all(round2.covers(HIGH[-1], t) for t in FRONT), "医疗未覆盖三路阻挡")
    with (
        BASE_PROFILE(),
        patch.dict(maps.EXTRA_SITES, {STAGE: (GROUND, HIGH, maps.EXTRA_SITES[STAGE][2])}),
        patch.dict(round2.LANES, {STAGE: FRONT}),
        patch.object(transfer, "scene", scene),
        patch.object(formal, "scene", scene),
    ):
        yield


@contextlib.contextmanager
def protocol():
    with patch.multiple(
        guide,
        ROOT=ROOT,
        PRIVATE=PRIVATE,
        SLOTS=SLOTS,
        STAGES=(STAGE,),
        profile=profile,
        plan=plan,
        config=config,
    ):
        yield


def initialize():
    for i in (1, 2, 3):
        file = Path("runs/guide9/runs") / f"guide-31-{i}" / "result.json"
        must(file.is_file(), "先保存原迁移对照")
    with protocol():
        return guide.initialize()


def report():
    with protocol():
        return guide.report()


def run(slots, key):
    with protocol():
        guide.batch(slots, key)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    args = cli.add_subparsers(dest="action", required=True)
    args.add_parser("init")
    r = args.add_parser("run")
    r.add_argument("--practice", action="store_true", required=True)
    r.add_argument("--key-file", type=Path, required=True)
    r.add_argument("--slots", nargs="+", choices=SLOTS, required=True)
    q = args.add_parser("report")
    q.add_argument("--out", type=Path)
    opt = cli.parse_args()
    if opt.action == "init":
        print(initialize())
    elif opt.action == "run":
        run(opt.slots, opt.key_file)
    else:
        doc = report()
        if opt.out:
            formal.write(opt.out, doc)
        print(study._json(doc["groups"]))
