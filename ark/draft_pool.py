"""在整份持有名单上固定抽样。同一个种子跨关共享禁用名单，随后才过滤技能与组队。"""

import hashlib
import json
from math import floor


def draw_key(stage, seed, tag, name):
    data = json.dumps([stage, seed, tag, name], ensure_ascii=False, separators=(",", ":")).encode()
    return int.from_bytes(hashlib.sha256(data).digest()[:8], "big")


def split(names, seed, *, full=False):
    names = list(names)
    if type(seed) is not int or not all(isinstance(n, str) and n.strip() for n in names):
        raise ValueError("需要整数种子和干员名")
    if len(set(names)) != len(names) or len(names) < 12:
        raise ValueError("名单重复或不足十二人")
    count = 0 if full else floor(len(names) * 0.5)
    ordered = sorted(names, key=lambda n: (draw_key("transfer", seed, "roster", n), n))
    banned, allowed = sorted(ordered[:count]), sorted(ordered[count:])
    if len(allowed) < 12:
        raise ValueError("抽禁后不足十二人")
    return dict(seed=seed, allowed=allowed, banned=banned, count=len(names))


def check_draft(roster, candidates, team):
    candidates = list(candidates)
    team = list(team)
    if len(candidates) != len(set(candidates)) or not set(candidates) <= set(roster["allowed"]):
        raise ValueError("候选池重复或越界")
    if len(team) != 12 or len(set(team)) != 12 or not set(team) <= set(candidates):
        raise ValueError("必须在可执行候选中选出十二名不同干员")
    return True
