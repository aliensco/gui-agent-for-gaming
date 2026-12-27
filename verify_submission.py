"""Verify the compressed submission with Python 3.11+, no game, network or extra packages."""

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STUDIES = {
    "formal28": 28,
    "round2c": 28,
    "fixed6": 6,
    "guide9": 9,
    "repair3": 3,
    "edge3": 3,
    "lanes3": 3,
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify():
    manifest = read(ROOT / "verification/submission.json")
    for name, value in manifest.items():
        p = ROOT / name
        require(
            p.resolve() == p and p.is_relative_to(ROOT) and p.is_file() and digest(p) == value, name
        )
    preview = ROOT / "verification/previews.csv"
    with preview.open(encoding="utf-8-sig", newline="") as stream:
        previews = list(csv.DictReader(stream))
    frames = {}
    results = {}
    seen = set()
    for study, count in STUDIES.items():
        base = ROOT / "runs" / study
        plan = read(base / "study.json")["data"]["slots"]
        require(len(plan) == count, study)
        tally = Counter()
        for slot, ticket in plan.items():
            f = base / "runs" / slot
            r = read(f / "result.json")
            log = f / "events.jsonl"
            require(digest(log) == r["events_sha256"] and r["events_sha256"] not in seen, slot)
            seen.add(r["events_sha256"])
            ev = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
            require(r["slot"] == slot and r["stage"] == ticket["stage"] and r["started"], slot)
            require(sum(e["event"] == "receipt" and e["ok"] for e in ev) == r["confirmed"], slot)
            require(ev[0]["event"] == "setup" and ev[-1]["event"] == "end", slot)
            if study in ("fixed6", "edge3"):
                require(
                    r["calls"] == r["cost_micro_cny"] == 0
                    and not any(e["event"] == "decision" for e in ev),
                    slot,
                )
            video = read(f / "video.json")
            require(
                video["events_sha256"] == r["events_sha256"]
                and video["clips"][0]["source_sha256"] == r["source_sha256"],
                slot,
            )
            if r["outcome"] == "win":
                require(
                    video["terminal"] == "settlement"
                    and r["stars"] in (1, 2, 3)
                    and not r["manual"],
                    slot,
                )
            for e in ev:
                if e["event"] == "frame":
                    frames[f"runs/{study}/runs/{slot}/" + e["image"]] = e["sha256"]
            tally[r["outcome"]] += 1
            if r["stars"] == 3:
                tally["three_stars"] += 1
        results[study] = dict(tally)
    for row in previews:
        require(
            frames[row["source"]] == row["original_sha256"] and row["preview"] in manifest,
            row["preview"],
        )
    base = ROOT / "runs/skill-pairs"
    cases = read(base / "pairs.json")["data"]["cases"]
    second = read(base / "repeat/pairs.json")["data"]["cases"]
    require(
        second == [{**c, "order": c["order"][::-1]} for c in cases],
        "crossover order or inputs",
    )
    four_valid = stable_change = 0
    valid = changed = 0
    require(sum(case["id"] == "guide-22-3-3" for case in cases) == 1, "figure 8")
    for case in cases:
        image = "runs/guide9/runs/" + case["slot"] + "/" + case["image"]
        if case["id"] == "guide-22-3-3":
            require(digest(ROOT / image) == frames[image], "original image")
        actions = []
        for mode in ("C", "D"):
            result = read(base / "responses" / (case["id"] + "-" + mode + ".json"))
            trace = result["trace"]
            require(result["id"] == case["id"] and result["condition"] == mode, case["id"])
            require(
                trace["context_sha256"] == case["context_sha256"]
                and trace["image_sha256"] == frames[image],
                case["id"],
            )
            actions.append(result["action"])
        if all(actions):
            valid += 1
            changed += actions[0] != actions[1]
        for mode in ("C", "D"):
            again = read(base / "repeat/responses" / (case["id"] + "-" + mode + ".json"))
            trace = again["trace"]
            require(
                again["id"] == case["id"]
                and again["condition"] == mode
                and trace["context_sha256"] == case["context_sha256"]
                and trace["image_sha256"] == frames[image],
                case["id"],
            )
            actions.append(again["action"])
        if all(actions):
            four_valid += 1
            stable_change += actions[:2] == actions[2:] and actions[0] != actions[1]
    repeat = read(base / "repeat/summary.json")["all"]
    require(
        (four_valid, stable_change) == (repeat["valid"], repeat["stable_change"]),
        "repeat totals",
    )
    summary = read(base / "summary.json")["all"]
    require(
        (len(cases), valid, changed) == (summary["n"], summary["valid"], summary["changed"]),
        "paired totals",
    )
    from ark.paper_check import check

    paper = check()
    return dict(
        ok=True,
        paper_tables=True,
        held_out=paper["held_out"],
        files=len(manifest),
        sessions=len(seen),
        previews=len(previews),
        results=results,
        pairs=len(cases),
        valid=valid,
        changed=changed,
        four_valid=four_valid,
        stable_change=stable_change,
    )


if __name__ == "__main__":
    print(json.dumps(verify(), ensure_ascii=False, indent=2))
