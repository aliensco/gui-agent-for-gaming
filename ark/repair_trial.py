"""Three post-hoc 2-4 practices. A separate engineering check after observing failures.

Uses exactly the guide prompts, key isolation and image-backed control path.
This group never participates in tuning, ranking or freezing E or F.
"""

import argparse
import contextlib
from pathlib import Path
from unittest.mock import patch

from . import field_guide as guide
from . import formal, pressure, study, transfer
from .pilot import must
from .round2 import maps

ROOT = Path("runs/repair3")
PRIVATE = Path("data/repair3-private")
STAGE = "2-4"
SLOTS = {f"repair-24-{i}": STAGE for i in range(1, 4)}
GROUND = [(1, 3, "up"), (1, 4, "up"), (1, 5, "up"), (2, 2, "up"), (4, 2, "down"), (4, 3, "right")]
HIGH = [(2, 3, "left"), (2, 4, "up"), (2, 5, "up"), (3, 5, "up"), (5, 3, "left"), (6, 4, "up")]
BASE_PLAN = guide.plan
BASE_CONFIG = guide.config
BASE_PROFILE = guide.profile
LIMIT = 10


class Probe(guide.Guided):
    placement_limit = LIMIT

    def exchange(self, before, after):
        return pressure.exchange(self.stage, self.actions, before, after)


def plan():
    doc = BASE_PLAN()
    doc["protocol"] = "post-hoc-pressure-2-4-v1"
    return doc


def config(stage):
    must(stage == STAGE, "仅限工程复测地图")
    settings = BASE_CONFIG(stage)
    settings.update(
        max_placements=LIMIT,
        opening="post-hoc-pressure-2-4-v1",
        warning_radius=pressure.RISK,
        enemy_examples=pressure.SAMPLES,
        detection_threshold=pressure.THRESHOLD,
        short_strip_min_px=5,
        purpose="使用已有2-4行为样本开发的工程复测，不回填留出集",
    )
    return settings


@contextlib.contextmanager
def profile():
    for sites, t in [(GROUND, "."), (HIGH, "^")]:
        must(all(maps.TERRAIN[STAGE][y][x] == t for x, y, _ in sites), "候选与地形不匹配")
    text = maps.EXTRA_SITES[STAGE][2]
    with (
        BASE_PROFILE(),
        patch.dict(maps.EXTRA_SITES, {STAGE: (GROUND, HIGH, text)}),
        patch.object(transfer, "scene", pressure.scene),
        patch.object(formal, "scene", pressure.scene),
    ):
        yield


@contextlib.contextmanager
def protocol():
    """Isolate all output folders and controller bindings, even on errors."""
    with patch.multiple(
        guide,
        ROOT=ROOT,
        PRIVATE=PRIVATE,
        SLOTS=SLOTS,
        STAGES=(STAGE,),
        Guided=Probe,
        config=config,
        profile=profile,
        plan=plan,
    ):
        yield


def initialize():
    # Development and the follow-up take place only after the original test and
    # same-stage controls. Do not overwrite any existing real study.
    for study_name, units in [
        ("round2c", ["test-" + g + str(i) for g in "EF" for i in (1, 2, 3)]),
        ("guide9", ["guide-24-" + str(i) for i in (1, 2, 3)]),
        ("fixed6", ["fixed-24-" + str(i) for i in (1, 2, 3)]),
    ]:
        must(
            all((Path("runs") / study_name / "runs" / s / "result.json").is_file() for s in units),
            "必须先完整保存原 2-4 对照",
        )
    pressure.templates()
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
    cmd = cli.add_subparsers(dest="action", required=True)
    cmd.add_parser("init")
    r = cmd.add_parser("run")
    r.add_argument("--practice", action="store_true", required=True)
    r.add_argument("--slots", nargs="+", choices=SLOTS, required=True)
    r.add_argument("--key-file", type=Path, required=True)
    q = cmd.add_parser("report")
    q.add_argument("--out", type=Path)
    opt = cli.parse_args()
    if opt.action == "init":
        print(initialize())
    elif opt.action == "run":
        run(opt.slots, opt.key_file)
    else:
        out = report()
        if opt.out:
            formal.write(opt.out, out)
        print(study._json(out["groups"]))
