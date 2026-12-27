"""Offline audit of the two studies, independent controls and paired decisions.

Run from the extracted course package. This command never contacts the game or model.
"""

import argparse
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from . import adb_study as adb
from . import (
    edge_trial,
    lane_audit,
    lane_trial,
    paper_check,
    repair_trial,
    repeat_pairs,
    role_swap,
    skill_pairs,
    study,
)
from . import field_guide as guide
from . import fixed_practice as fixed
from . import round2_verify as verify
from .round2_verify import require
from .transfer_report import sha


def check_intervals(periods):
    previous = None
    for start, end, label in sorted(periods):
        require(start.tzinfo and end.tzinfo and end > start, f"{label} 时间记录无效")
        require(previous is None or start > previous, f"{label} 检出两局并行")
        previous = end


def check_playback(folder, clip):
    from .share_video import timeline

    times = timeline(folder / clip["filename"], clip["cutoff_s"])
    gap = max(b - a for a, b in zip(times, times[1:]))
    require(
        len(times) == clip["frames"]
        and abs(times[0] - clip["first_pts_s"]) <= 1e-4
        and abs(times[-1] - clip["last_pts_s"]) <= 1e-4
        and abs(gap - clip["max_pts_gap_s"]) <= 1e-4,
        "补充组解码时间轴异常",
    )
    if clip["cutoff_s"] is not None:
        count = sum(t >= clip["cutoff_s"] for t in times)
        require(
            count == clip["masked_frames"]
            and len(times) - count == clip["first_mask_frame"]
            and abs(times[-count] - clip["first_mask_pts_s"]) <= 1e-4,
            "补充组遮盖帧范围异常",
        )


def supplemental(bundle, module, deep):
    folder = bundle.root / module.ROOT
    doc = module.report()
    require(doc == study._read(folder / "summary.json"), "补充组汇总与事件复算不一致")
    require(
        [r["slot"] for r in doc["rows"]] == list(module.SLOTS),
        "补充组缺席或重复",
    )
    verify.directory(folder, {"runs", "summary.json", "study.json"})
    verify.directory(folder / "runs", set(module.SLOTS))
    for f in ("summary.json", "study.json"):
        bundle.check(folder / f)
    frame_count = 0
    clip_count = 0
    for row in doc["rows"]:
        slot = folder / "runs" / row["slot"]
        events, images, omitted = verify.slot_files(bundle, slot)
        require(
            row["started"] and not row["manual"] and row["media"] == "ready" and not omitted,
            f"{slot.name} 证据不全或存在干预",
        )
        if module in (fixed, edge_trial):
            require(row["calls"] == row["cost_micro_cny"] == 0, "固定对照存在模型调用")
        bundle.remember("logs", row["events_sha256"])
        for name, digest in images.items():
            require(bundle.check(slot / name) == digest, f"{slot.name}/{name} 画面不匹配")
        media = adb._manifest(slot, row)
        require(
            [x["utc"] for x in events if x["event"] == "recording"]
            == [media["clips"][0]["capture_request_utc"]]
            and media["log_outcomes"]
            == sorted({e["event"] for e in events} & {"failed", "settlement", "timeout"})
            and media["stable_badges"] == media["clips"][-1]["stable_badges"]
            and (media["stable_badges"] is None or media["stable_badges"] == row["stars"]),
            f"{slot.name} 视频和事件不匹配",
        )
        for clip in media["clips"]:
            verify.check_clip(bundle, slot, clip)
            if deep:
                check_playback(slot, clip)
        frame_count += len(images)
        clip_count += len(media["clips"])
    bundle.require_complete(module.ROOT.as_posix())
    return dict(
        study=folder.name,
        episodes=len(doc["rows"]),
        frames=frame_count,
        clips=clip_count,
        outcomes=dict(Counter(r["outcome"] for r in doc["rows"])),
        calls=sum(r["calls"] for r in doc["rows"]),
    )


def audit(deep=False):
    base = Path.cwd().resolve()
    path = base / "verification" / "sha256.json"
    initial = sha(path)
    bundle = verify.Bundle(base, verify.load_manifest(path))
    plans = [verify.preflight(bundle, name) for name in verify.PLANS]
    rounds = [verify.verify_round(bundle, p, doc, deep) for p, doc in plans]
    additions = [
        supplemental(bundle, m, deep) for m in (fixed, guide, repair_trial, edge_trial, lane_trial)
    ]
    intervals = []
    for cohort in rounds + additions:
        for folder in (base / "runs" / cohort["study"] / "runs").iterdir():
            events = study._timeline(folder / "events.jsonl")
            intervals.append(
                (
                    datetime.fromisoformat(events[0]["utc"]),
                    datetime.fromisoformat(events[-1]["utc"]),
                    cohort["study"] + "/" + folder.name,
                )
            )
    check_intervals(intervals)
    require(len(intervals) == len(bundle.seen["logs"]) == 80, "实验局数不匹配")
    pairs = skill_pairs.report(False)
    repeats = repeat_pairs.report(False)
    require(repeats["all"]["n"] == pairs["all"]["n"], "重复对照样本量不符")
    mixed = role_swap.run(verify=True)
    require(lane_audit.audit(check=True) == 6, "三路覆盖统计样本量不一致")
    tables = paper_check.check()
    require(pairs["all"]["changed"] == mixed["groups"]["全部"]["changed"], "配对及交叉统计不符")
    for name in bundle.manifest:
        if name not in bundle.checked:
            bundle.check(base / name)
    require(sha(path) == initial, "复核期间清单改变")
    return dict(
        ok=True,
        episodes=len(intervals),
        held_out=tables["held_out"],
        formal=rounds,
        supplemental=additions,
        pairs=pairs["all"],
        repeats=repeats["all"],
        verified_files=len(bundle.checked),
        manifest_sha256=initial,
        video_decoded=deep,
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--deep", action="store_true", help="额外解码全部视频并核对遮盖和时间轴")
    opt = cli.parse_args()
    print(json.dumps(audit(opt.deep), ensure_ascii=False, indent=2))
