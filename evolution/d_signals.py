"""用场景代价标注『值得打断』，不以旧模型是否部署为监督。"""

import json
from collections import Counter
from itertools import product
from pathlib import Path

FEATURES = "can_act near_open nearby lost casualty target_ready newly_lit holding due".split()
OUTPUT = ("skip", "notify", "pause")
MODEL = Path(__file__).with_name("d_when.json")


def preference(can_act, near_open, nearby, lost, casualty, target_ready, newly_lit, holding, due):
    # 显式专家标签，不从游戏结局倒灌，不声称是最优操作真值。
    emergency = near_open or lost or casualty
    if can_act and (emergency or target_ready or (newly_lit and not holding)):
        return 2
    return int(emergency or nearby or due or newly_lit)


def fit(rows):
    labels = Counter(y for _, y in rows)
    if len(labels) == 1:
        return next(iter(labels))

    def split(i):
        parts = [[r for r in rows if r[0][i] == b] for b in (0, 1)]
        return sum(
            sum(v * v for v in Counter(y for _, y in a).values()) / len(a) for a in parts if a
        ), parts

    varied = [i for i in range(len(rows[0][0])) if len({x[i] for x, _ in rows}) > 1]
    if not varied:
        return min(labels, key=lambda k: (-labels[k], k))
    i = max(varied, key=lambda k: split(k)[0])
    _, children = split(i)
    return [i, fit(children[0]), fit(children[1])]


def vote(tree, x):
    while isinstance(tree, list):
        i, left, r = tree
        tree = r if x[i] else left
    return tree


def predict(tree, x):
    return OUTPUT[vote(tree, x)]


def build():
    cases = [(x, preference(*x)) for x in product((0, 1), repeat=len(FEATURES)) if not x[1] or x[2]]
    tree = fit(cases)
    assert all(predict(tree, x) == OUTPUT[y] for x, y in cases)
    MODEL.write_text(json.dumps(dict(features=FEATURES, examples=len(cases), tree=tree)) + "\n")


class Screen:
    def __init__(self, merge=True):
        self.merge = merge
        self.lanes = {}
        self.seq = 0
        data = json.loads(MODEL.read_text())
        assert data["features"] == FEATURES
        self.tree = data["tree"]
        self.lit = set()
        self.hp = self.slots = None
        self.seen = ()
        self.last = -100.0
        self.last_alert = -100.0
        self.asked = set()
        self.deployed = 0

    def retry(self):
        self.asked.clear()
        self.lit = set()
        self.seen = ()
        self.lanes.clear()

    def step(self, hud, lit, alerts, n, goal, now, *, flight=False):
        lost = self.hp is not None and hud["life"] < self.hp
        dead = self.slots is not None and hud["slots"] > self.slots
        if n != self.deployed:
            self.asked.clear()
        sig = tuple(sorted((a["door"], a["open"], a["steps"] <= 2) for a in alerts))
        crossing = bool(sig) and (sig != self.seen or now - self.last_alert >= 2.5)
        self.seq += 1
        if self.merge:
            # 同一门同类怪消失不足四帧仍算同一波。另一条无人接应的门、被突破或新卡亮起立刻重评。
            crossing = False
            for a in alerts:
                key = (tuple(a["door"]), a.get("kind"))
                now_open = a["open"] or a["steps"] <= 1
                last, was_open = self.lanes.get(key, (-100, False))
                if last + 4 < self.seq or (now_open and not was_open):
                    crossing = True
                self.lanes[key] = (self.seq, now_open or (last + 4 >= self.seq and was_open))
        fresh = lit - self.lit - self.asked
        ready = bool(goal and goal in lit and goal not in self.asked)
        enough = bool(lit and hud["slots"] > 0)
        danger = any(a["open"] or a["steps"] <= 1 for a in alerts)
        x = [
            enough,
            flight or (danger and (crossing or bool(fresh) or ready)),
            flight or (bool(sig) and crossing),
            lost,
            dead,
            ready,
            bool(fresh),
            bool(goal),
            now - self.last >= 12.0,
        ]
        mode = predict(self.tree, x)
        if mode == "pause" and (not enough or hud["kills"] == hud["total"]):
            mode = "notify"
        self.hp, self.slots, self.seen, self.lit, self.deployed = (
            hud["life"],
            hud["slots"],
            sig,
            lit,
            n,
        )
        if mode != "skip":
            self.last = now
            if alerts:
                self.last_alert = now
        if mode == "pause":
            self.asked.update(lit)
        return mode, dict(zip(FEATURES, map(int, x)))


def speed(*, cost, price, danger, first, slow):
    return (
        1 if danger or (slow and first and price is not None and price - 2 <= cost <= price) else 2
    )


if __name__ == "__main__":
    build()
