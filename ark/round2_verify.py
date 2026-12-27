"""只读复核已解压的双轮 56 局公开证据。默认逐文件核验，无需设备或网络。"""

import argparse
import csv
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

from . import adb_study as adb
from . import study
from .transfer_report import sha

# Digests of the seeded schedules, including the initial Skill text and all ordered slots.
PLANS = {
    "formal28": "071b6b3f903b49e877ceb3d0319ad13de394b316b36a5997ab52726a1a699dd1",
    "round2c": "39441cf6ac2d8aba8346b16243999cf61cc63b743db7b650e8000b1bc2857365",
}
ROUND_FILES = {
    "study.json",
    "schedule.csv",
    "E-next.json",
    "F-next.json",
    "E-frozen.json",
    "F-frozen.json",
    "report.json",
    "report.md",
    "episodes.csv",
    "groups.csv",
}
SLOT_FILES = {
    "settings.json",
    "ticket.json",
    "events.jsonl",
    "recording.json",
    "result.json",
    "video.json",
}


def require(test, why):
    if not test:
        raise ValueError(why)


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "清单包含重复键")
        result[key] = value
    return result


def load_manifest(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys)
    require(isinstance(data, dict) and data, "清单为空或格式错误")
    for key, digest in data.items():
        require(
            isinstance(digest, str)
            and re.fullmatch("[a-f0-9]{64}", digest)
            and not any(part in {"", ".", ".."} for part in key.split("/"))
            and "\\" not in key
            and ":" not in key,
            "清单使用了无效相对路径或摘要",
        )
    return data


class Bundle:
    def __init__(self, root, manifest):
        self.root = Path(root).resolve()
        self.manifest = manifest
        self.checked = set()
        self.seen = {"logs": set(), "sources": set(), "videos": set()}
        self.last_end = None

    def check(self, path, *, observed=None):
        """Use an already verified digest only for PNGs after adb.checked_row."""
        name = path.relative_to(self.root).as_posix()
        require(name in self.manifest, f"清单缺少 {name}")
        require(
            path.resolve() == path
            and path.is_file()
            and (path.stat().st_size or (path.name == "__init__.py" and not name.startswith("runs/"))),
            f"缺少、重定向或空文件 {name}",
        )
        digest = sha(path) if observed is None else observed
        require(self.manifest[name] == digest, f"文件摘要错误 {name}")
        self.checked.add(name)
        return digest

    def remember(self, category, digest):
        require(digest not in self.seen[category], f"跨局复用证据 {category}")
        self.seen[category].add(digest)

    def require_complete(self, prefix):
        wanted = {key for key in self.manifest if key.startswith(prefix + "/")}
        actual = {key for key in self.checked if key.startswith(prefix + "/")}
        require(
            wanted == actual, f"{prefix} 清单含未验证或缺失的证据 {sorted(wanted - actual)[:3]}"
        )


def directory(path, expected):
    require(path.is_dir() and path.resolve() == path, f"目录缺失或重定向 {path.name}")
    entries = list(path.iterdir())
    actual = {entry.name for entry in entries}
    require(
        actual == expected and all(x.resolve() == x for x in entries),
        f"{path.name} 目录内容不符，缺少 {sorted(expected - actual)[:3]}，"
        f"多出 {sorted(actual - expected)[:3]} 或存在重定向",
    )


def preflight(bundle, name):
    root = bundle.root / "runs" / name
    directory(root, ROUND_FILES | {"runs"})
    for filename in sorted(ROUND_FILES):
        bundle.check(root / filename)
    doc = study._unlock(root / "study.json")
    require(study._digest(study._json(doc)) == PLANS[name], f"{name} 非预登记的 2026 排程")
    directory(root / "runs", set(doc["slots"]))
    return root, doc


def slot_files(bundle, folder):
    for filename in sorted(SLOT_FILES):
        bundle.check(folder / filename)
    events = study._timeline(folder / "events.jsonl")
    manifest = study._read(folder / "video.json")
    names = [clip["filename"] for clip in manifest["clips"]]
    require(names in (["trial.mp4"], ["trial.mp4", "continuation.mp4"]), "视频文件名或段数不符")
    images = {e["image"]: e["sha256"] for e in events if e["event"] == "frame"}
    require(len(images) == sum(e["event"] == "frame" for e in events) > 0, "帧名重复或无记录")
    required = SLOT_FILES | set(names)
    omitted = set()
    if folder.parent.parent.name == "formal28" and folder.name == "E1-E1":
        # Never read the private tail. The pinned exception is independently checked by _derive.
        required.add(adb._OMISSIONS)
        bundle.check(folder / adb._OMISSIONS)
        omitted = {r["image"] for r in study._read(folder / adb._OMISSIONS)["omitted"]}
        require(
            omitted == {f"{i:03d}-transition.png" for i in range(34, 42)}
            and omitted <= images.keys(),
            "首轮隐私省略范围不符",
        )
    present = {k: v for k, v in images.items() if k not in omitted}
    require(all(re.fullmatch(r"[0-9]{3,}-[a-z0-9-]+\.png", k) for k in present), "非法帧名")
    directory(folder, required | set(present))
    return events, present, len(omitted)


def check_clip(bundle, folder, clip):
    actual = bundle.check(folder / clip["filename"])
    require(actual == clip["sha256"], "视频摘要与转码清单不符")
    bundle.remember("videos", actual)
    bundle.remember("sources", clip["source_sha256"])
    n = clip["frames"]
    start, end = clip["first_pts_s"], clip["last_pts_s"]
    require(
        type(n) is int
        and n > 1
        and 0 <= start < end
        and 0 < clip["max_pts_gap_s"] <= end - start + 1e-4
        and abs(clip["end_s"] - clip["start_s"] - end + start) <= 1e-4
        and start <= clip["first_hud_s"] <= clip["last_hud_s"] <= end,
        "视频帧数或时间轴登记异常",
    )
    if clip["cutoff_s"] is not None:
        require(
            type(clip["masked_frames"]) is int
            and clip["first_mask_frame"] == n - clip["masked_frames"]
            and clip["cutoff_s"] - 1e-6 <= clip["first_mask_pts_s"] <= end
            and clip["first_mask_pts_s"] - clip["cutoff_s"] <= clip["max_pts_gap_s"] + 1e-4,
            "遮盖范围或时间点异常",
        )
    if clip["terminal"] == "settlement":
        require(
            clip["cutoff_s"] is not None
            and clip["cutoff_s"] <= clip["first_settlement_pts_s"] <= end,
            "结算先于隐私遮挡",
        )


def verify_slot(bundle, root, doc, slot, deep):
    folder = root / "runs" / slot
    events, visible, omitted = slot_files(bundle, folder)
    # The plan digest excludes injected caches. _row dispatches to adb.checked_row,
    # which derives the result, checks PNG hashes/sizes, receipt and model bindings.
    row = study._row(root, doc, slot)
    require(row["started"] and not row["manual"], "未启动或存在人工接管")
    bundle.remember("logs", row["events_sha256"])
    for filename, observed in visible.items():
        bundle.check(folder / filename, observed=observed)
    start, end = [datetime.fromisoformat(e["utc"]) for e in (events[0], events[-1])]
    require(
        start.tzinfo
        and end.tzinfo
        and start < end
        and (bundle.last_end is None or start > bundle.last_end),
        "两局时间重叠或未按计划次序执行",
    )
    bundle.last_end = end
    meta = adb._manifest(folder, row)
    rec = [e["utc"] for e in events if e["event"] == "recording"]
    require(rec == [meta["clips"][0]["capture_request_utc"]], "视频启动事件绑定异常")
    statuses = {e["event"] for e in events} & {"timeout", "failed", "settlement"}
    if meta.get("privacy_abort"):
        statuses.update(("abort", "result_title"))
    if meta.get("recovery"):
        require("abort" in {e["event"] for e in events}, "重建视频必须记录实际中断")
        statuses.add("abort")
    require(
        meta["log_outcomes"] == sorted(statuses)
        and meta["stable_badges"] == meta["clips"][-1]["stable_badges"]
        and (
            meta["stable_badges"] is None
            or row["stars"] is None
            or meta["stable_badges"] == row["stars"]
        ),
        "视频状态或星数与日志不符",
    )
    for clip in meta["clips"]:
        check_clip(bundle, folder, clip)
    if deep:
        adb.verify_adb_media(folder, study._ticket(root, doc, slot))
    return row, len(visible), omitted, len(meta["clips"])


def check_evolution(root, doc):
    frozen = {}
    for group in ("E", "F"):
        change = study._unlock(root / f"{group}-next.json")
        scores = study._scores(root, doc, group, 1)
        require(
            change["scores"] == scores
            and change["reviewer"].strip()
            and change["proposals"].keys() <= set(study.AXES),
            "第一代排名或复核异常",
        )
        candidates, children = {}, {}
        for axis in study.AXES:
            parent = study._top(scores, axis)
            if axis in change["proposals"]:
                other, text = study._child(root, doc, group, axis, change["proposals"][axis])
                children[other] = text
            else:
                other = next(k for k in doc["skills"] if k.startswith(axis) and k != parent)
            candidates[axis] = [parent, other]
        require(
            change["candidates"] == candidates and change["children"] == children, "候选传承不符"
        )
        lock = study._unlock(root / f"{group}-frozen.json")
        require(lock == study._freeze_data(root, doc, group), "第二代冻结内容与排名不符")
        frozen[group] = lock["winners"]
    return frozen


def table(path, expected):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        actual = list(reader)
    require(
        len(actual) == len(expected) and reader.fieldnames == list(expected[0]),
        f"{path.name} 行列不匹配",
    )
    for i, (observed, row) in enumerate(zip(actual, expected, strict=True), 2):
        require(
            observed == {k: "" if v is None else str(v) for k, v in row.items()},
            f"{path.name} 第 {i} 行与复算不符",
        )


def check_reports(root, doc, rows):
    schedule, episodes, split = [], [], {}
    fields = (
        "slot phase stage group generation p_id e_id p_hash e_hash model settings_sha256 started "
        "manual outcome life max_life kills total_enemies first_deploy_ok calls actions confirmed "
        "invalid duration_ms cost_micro_cny failures video events settlement stars source_sha256 "
        "events_sha256 video_status unknown_usage hud_sources"
    ).split()
    keys = ("phase", "stage", "group", "generation")
    for row in rows:
        spec = doc["slots"][row["slot"]]
        schedule.append(
            dict(
                slot=row["slot"],
                stage=row["stage"],
                phase=row["phase"],
                group=row["group"],
                generation=row["generation"],
                axis=spec["axis"],
                p_id=row["p_id"],
                e_id=row["e_id"],
                candidates=json.dumps(spec["pair"]),
                status=row["outcome"],
            )
        )
        simplified = row | dict(
            failures=", ".join(row["failures"]),
            video_status="ready",
            hud_sources=json.dumps(row["hud_sources"]),
        )
        episodes.append({k: simplified[k] for k in fields})
        split.setdefault(tuple(row[k] for k in keys), []).append(row)
    groups = [
        dict(zip(keys, key, strict=True)) | study.summarize(part) for key, part in split.items()
    ]
    table(root / "schedule.csv", schedule)
    table(root / "episodes.csv", episodes)
    table(root / "groups.csv", groups)
    report = dict(
        planned=28,
        started=28,
        missing=[],
        groups=groups,
        backend="adb",
        media=dict.fromkeys(doc["slots"], "ready"),
        pending_video=[],
    )
    require(study._read(root / "report.json") == report, "汇总与复核数据不符")


def verify_round(bundle, root, doc, deep=False):
    counts = Counter()
    rows = []
    settings = {}
    for slot in doc["slots"]:
        try:
            row, frames, omitted, clips = verify_slot(bundle, root, doc, slot, deep)
            cfg = study._read(root / "runs" / slot / "settings.json")
            for stage, old in settings.items():
                study._same_settings(old, cfg, row["stage"] == stage)
            settings[row["stage"]] = cfg
        except (ValueError, KeyError, TypeError, OSError, IndexError) as exc:
            raise ValueError(f"{root.name}/{slot} · {exc}") from exc
        counts.update(frames=frames, omitted=omitted, clips=clips)
        rows.append(row)
    winners = check_evolution(root, doc)
    check_reports(root, doc, rows)
    bundle.require_complete(f"runs/{root.name}")
    return dict(
        study=root.name,
        episodes=len(rows),
        **counts,
        winners=winners,
        outcomes=dict(Counter(r["outcome"] for r in rows)),
    )


def verify(root, manifest=None, deep=False):
    root = Path(root).resolve()
    path = Path(manifest) if manifest else root / "verification" / "sha256.json"
    fingerprint = sha(path)
    bundle = Bundle(root, load_manifest(path))
    plans = [preflight(bundle, name) for name in PLANS]
    rounds = [verify_round(bundle, p, doc, deep) for p, doc in plans]
    require(
        len(bundle.seen["logs"]) == 56 and len(bundle.seen["sources"]) >= 56, "局次或原片数不足"
    )
    require(sha(path) == fingerprint, "复核期间清单发生改变")
    return dict(
        ok=True,
        episodes=56,
        scope="runs/formal28 + runs/round2c",
        manifest_sha256=fingerprint,
        files=len(bundle.checked),
        video_decoded=deep,
        rounds=rounds,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."), help="解压目录")
    parser.add_argument("--manifest", type=Path, help="默认使用解压目录的 verification/sha256.json")
    parser.add_argument("--deep", action="store_true", help="额外逐帧解码并验证遮挡，耗时较长")
    args = parser.parse_args()
    try:
        result = verify(args.root, args.manifest, args.deep)
    except (
        ValueError,
        KeyError,
        TypeError,
        OSError,
        ImportError,
        IndexError,
        StopIteration,
    ) as exc:
        parser.exit(1, json.dumps(dict(ok=False, error=str(exc)), ensure_ascii=False) + "\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
