"""Independent, post-hoc strategy study. Never modifies the original 28-slot studies."""

import argparse
import contextlib
import json
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from . import adb_study, formal, formal_nav, round2, study, transfer
from .brain import Brain
from .pilot import must
from .round2 import maps
from .study import _digest, _json, _read

ROOT = Path("runs/guide9")
PRIVATE = Path("data/guide9-private")
STAGES = ("2-2", "3-1", "2-4")
SLOTS = {f"guide-{s.replace('-', '')}-{i}": s for s in STAGES for i in range(1, 4)}
RULES = ("guide-space", "guide-cost")
# Relative offsets at the observed promotion tiers. Use only the default ranges,
# not temporary skill effects. Source: MaaResource/resource/battle_data.json.
RANGES = {
    "能天使": [[x, y] for y in range(-1, 2) for x in range(4)],
    "克洛丝": [[x, y] for y in range(-1, 2) for x in range(4)],
    "艾雅法拉": [[x, y] for y in range(-1, 2) for x in range(4) if x <= 2 or y == 0],
    "炎熔": [[x, y] for y in range(-1, 2) for x in range(3)],
    "夜莺": [[x, y] for y in range(-1, 2) for x in range(-1, 3)],
}


def texts():
    return [(study.SKILLS / key / "SKILL.md").read_text(encoding="utf-8") for key in RULES]


def plan():
    p, e = texts()
    return dict(
        protocol="post-hoc-guide-v1",
        slots={
            s: dict(
                slot=s,
                stage=stage,
                phase="guide",
                group="D",
                generation=0,
                model="deepseek-flash",
                p_id="G-P",
                e_id="G-E",
                p_text=p,
                e_text=e,
                p_hash=_digest(p),
                e_hash=_digest(e),
            )
            for s, stage in SLOTS.items()
        },
    )


def route_support(im, stage):
    """Opening-only weak cue. Count thin red paths separately from the red gates."""
    values = []
    for tile in round2.LANES[stage]:
        x, y = maps.center(stage, *tile)
        # Exclude HUD and card bar; no motion claims for single frames.
        patch = im[max(83, y - 82) : min(586, y + 50), max(0, x - 95) : min(1280, x + 90)]
        b, g, r = cv2.split(patch.astype(np.int16))
        red = r - g
        mask = ((red > 9) & (red > cv2.blur(red, (9, 9)) + 5) & (r > b + 2)).astype(np.uint8)
        # A long thin path is evidence; short health bars are downweighted.
        best = 0
        lines = cv2.HoughLinesP(mask, 1, np.pi / 180, 15, minLineLength=34, maxLineGap=7)
        for a, b, c, d in () if lines is None else lines.reshape(-1, 4):
            best = max(best, round(float(np.hypot(int(c - a), int(d - b)))))
        values.append([list(tile), best])
    return values


def footprint(site, operator):
    x, y, d = site
    points = set()
    for a, b in RANGES[operator]:
        u, v = {"right": (a, b), "down": (-b, a), "left": (-a, -b), "up": (b, -a)}[d]
        points.add((x + u, y + v))
    return points


def enrich(snap, stage, im, deployed):
    """Attach tool observations for both experimental conditions without selecting an action."""
    if snap is None:
        return
    hud, state, board = snap
    lanes = round2.LANES[stage]
    supports = []
    high = maps.EXTRA_SITES[stage][1]
    friends = [tuple(a["tile"]) for a in deployed]
    present = {c["name"] for c in state["cards"] if c["available"]}
    if not deployed:
        lines = route_support(im, stage)
        strongest = sorted(lines, key=lambda x: -x[1])
        cue = (
            f"较强线段经过{strongest[0][0]}附近，优先检查该路。"
            if strongest[0][1] >= 60 and strongest[0][1] - strongest[1][1] >= 12
            else "路线线索不足，不能推断空路。"
        )
        board["description"] += (
            f" 各要道附近红色线段[格,像素长度]{lines}。{cue}只作开局提示，光效可能误检。"
        )
    for s in high:
        key = list(s[:2])
        for who in sorted(present.intersection(RANGES)):
            if key not in board["legal"].get(who, []):
                continue
            zone = footprint(s, who)
            if who == "夜莺":
                supports.append(
                    [who, key, sum(t in zone for t in friends), sum(t in zone for t in lanes)]
                )
            else:
                viable = [
                    m
                    for m in high
                    if m != s
                    and tuple(m[:2]) not in friends
                    and all(round2.covers(m, t) for t in [*friends, key])
                ]
                future = max((sum(round2.covers(m, t) for t in lanes) for m in viable), default=0)
                supports.append([who, key, sum(t in zone for t in lanes), future])
    if supports:
        board["description"] += (
            f" 当前[高台干员,格,射程内要道数,若此后医疗覆盖全队还能照顾几处要道]，夜莺的后两列为覆盖已部署人数与要道数。{supports}。"
        )
    board["ranges"] = {k: v for k, v in RANGES.items() if k in present}
    return hud, state, board


def scene(stage, im, deployed, digest):
    return enrich(round2.scene(stage, im, deployed, digest), stage, im, deployed)


@contextlib.contextmanager
def profile():
    # Keep the original three studies untouched. 3-1's rightmost position had
    # a right-clipped selector during transfer-D. The adjacent road is x=6.
    ground, high, desc = maps.EXTRA_SITES["3-1"]
    g = [s for s in ground if s[:2] != (8, 2)] + [(6, 2, "left")]
    must(maps.TERRAIN["3-1"][2][6] == ".", "3-1地形已变化")
    with (
        round2.profile(),
        patch.object(round2, "STATIC", False),
        patch.dict(maps.EXTRA_SITES, {"3-1": (g, high, desc)}),
        patch.dict(round2.LANES, {"3-1": [(6, 2), (7, 3), (7, 4)]}),
        patch.object(formal_nav, "ROOT", ROOT),
        patch.object(transfer, "scene", scene),
        patch.object(formal, "scene", scene),
    ):
        yield


def config(stage):
    cfg = round2.settings(stage)
    cfg.update(
        opening="post-hoc-guide-v1",
        opening_filter=False,
        range_sha256=_digest(_json(RANGES)),
        guide_lanes=round2.LANES[stage],
    )
    return json.loads(_json(cfg))


class Guided(round2.Registered):
    def __init__(self, slot, key, spec):
        self.spec = spec
        self.slot = slot
        self.study = ROOT
        self.bin = PRIVATE / slot
        self.check_global()
        transfer.Transfer.__init__(self, spec["stage"], ROOT / "runs" / slot, key)
        self.bin.mkdir(parents=True, exist_ok=False)
        formal.write(self.root / "ticket.json", spec)
        formal.write(self.root / "settings.json", config(self.stage))
        self.model = Brain(
            "D", spec["p_text"], spec["e_text"], max_calls=20, client=self.model.client
        )
        self.model.preflight()
        self.toggled = False


def initialize():
    must(not ROOT.exists() and not PRIVATE.exists(), "补充组已登记")
    (ROOT / "runs").mkdir(parents=True)
    with profile():
        doc = plan()
        doc.update(settings={s: config(s) for s in STAGES})
        study._lock(ROOT / "study.json", doc)
    return list(doc["slots"])


def schedule():
    doc = study._unlock(ROOT / "study.json")
    with profile():
        expected = plan()
        expected.update(settings={s: config(s) for s in STAGES})
    must(doc == expected, "独立补充组的已登记条件发生变化")
    return doc


def derive(folder, spec, doc):
    must(doc["settings"][spec["stage"]] == _read(folder / "settings.json"), "补充参数不符")
    row, _, _ = adb_study._derive(folder, spec)
    return row


def batch(slots, key):
    doc = schedule()
    must(len(set(slots)) == len(slots) and set(slots) <= set(SLOTS), "局号异常")
    with profile():
        for slot in slots:
            spec = doc["slots"][slot]
            folder = ROOT / "runs" / slot
            must(not folder.exists() and not (PRIVATE / slot).exists(), "已使用局号")
            print("prepare", slot, spec["stage"], flush=True)
            formal_nav.Navigator().prepare(spec["stage"])
            trial = Guided(slot, key, spec)
            try:
                trial.run()
            except Exception as exc:
                trial.log("abort", error=type(exc).__name__)
                raise
            finally:
                trial.finish()
            row = derive(folder, spec, doc)
            formal.write(folder / "result.json", row)
            print(
                "finished",
                slot,
                row["outcome"],
                row["stars"],
                row["confirmed"],
                row["failures"],
                flush=True,
            )
            if row["outcome"] == "interrupted":
                break


def report():
    doc = schedule()
    out = []
    for slot, spec in doc["slots"].items():
        folder = ROOT / "runs" / slot
        row = derive(folder, spec, doc)
        must(row == _read(folder / "result.json"), "补充组记录复算不符")
        row["media"] = adb_study.media_status(folder, row)
        out.append(row)
    must(len({r["source_sha256"] for r in out}) == len(out), "原片复用")
    return dict(
        rows=out,
        groups=[
            dict(stage=s, **study.summarize([r for r in out if r["stage"] == s])) for s in STAGES
        ],
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    q = p.add_subparsers(dest="action", required=True)
    q.add_parser("init")
    r = q.add_parser("run")
    r.add_argument("--practice", required=True, action="store_true")
    r.add_argument("--slots", nargs="+", choices=SLOTS, required=True)
    r.add_argument("--key-file", type=Path, required=True)
    x = q.add_parser("report")
    x.add_argument("--out", type=Path)
    opt = p.parse_args()
    if opt.action == "run":
        batch(opt.slots, opt.key_file)
    elif opt.action == "init":
        print(initialize())
    else:
        results = report()
        if opt.out:
            formal.write(opt.out, results)
        print(_json(results["groups"]))
