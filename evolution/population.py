"""D 维护版本与配对。paths 顺序为先空间、后费用。"""

import re
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_policy(group, spec):
    paths = []
    texts = []
    if group in ("G2", "G3"):
        for role, key in [("spatial", "p_id"), ("resource", "e_id")]:
            version = spec[key]
            if not version or not re.fullmatch(r"[A-Za-z0-9_-]+", version):
                raise ValueError("非法 Skill 版本")
            path = Path("skills", role, version, "SKILL.md")
            texts.append((ROOT / path).read_text(encoding="utf-8").strip())
            paths.append(path.as_posix())
    return dict(group=group, paths=paths, **spec), texts


def pairings(space=("P1", "P2"), economy=("E1", "E2")):
    return list(product(space, economy))
