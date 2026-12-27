"""Offline export of a closed, logged 720p practice. Never contacts Android or a model."""

import argparse
import hashlib
import json
import math
import os
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

import cv2
import numpy as np

from ark.share_video import ffmpeg, redact, timeline

RUNS = Path(__file__).resolve().parents[1] / "runs"
REFS = {
    "formation": ("ark-17-pilot/003-formation.png", (1034, 419, 1167, 627)),
    "loading": ("ark-17-pilot/021-load.png", (547, 281, 733, 320)),
    "battle": ("ark-17-pilot/027-decision.png", (602, 51, 677, 72)),
    "failed": ("ark-p16/020-transition.png", (125, 314, 411, 420)),
    "settlement": ("ark-17-pilot/result/capture-00001.png", (55, 130, 355, 209)),
}

# Offline-only reference. On 2-1 the direction selector moves the map and
# overlaps the practice ribbon. HUD icons stay put even when the gates move.
HUD_FILE = "formal28/runs/test-F2/032-feedback.png"
HUD_SHA256 = "df20c6b633a16348d4ff54dbf1feae11b795d09049b2d53d53cb32bfab22443a"
# 3-1 会合的第一个载入画面。半透明标题叠在黑色三角标志上，
# 与稍后通用 OPERATION 字样不同。只能作为 loading，不能作为战斗证据。
TITLE31_FILE = "round2c/runs/transfer-C/005-transition.png"
TITLE31_SHA256 = "d69e131d3351bd306ce632766be0955fb538574883b6bc1b0b251bf5e6aedfef"
TITLE31_BOXES = (
    (527, 324, 751, 510),  # 关卡号和中文关卡名
    (542, 164, 739, 261),  # 标志顶部
    (399, 473, 520, 551),  # 标志左右下角
    (761, 461, 887, 553),
)
HUD_BOXES = {
    "gear": (53, 30, 105, 76),
    "pause": (1186, 37, 1233, 71),
    "enemy": (480, 8, 532, 49),
    "tower": (675, 11, 720, 48),
    "cost": (1161, 496, 1203, 538),
    "remaining": (1080, 551, 1212, 578),
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def templates(stage=None):
    refs = {}
    for kind, (file, (x, y, x2, y2)) in REFS.items():
        im = cv2.imdecode(np.frombuffer((RUNS / file).read_bytes(), np.uint8), 0)
        require(im is not None, f"无法读取参考图 {kind}")
        refs[kind] = im[y:y2, x:x2].copy()
    if stage in {"2-1","2-2","2-4","3-1"}:
        data = (RUNS / HUD_FILE).read_bytes()
        require(hashlib.sha256(data).hexdigest() == HUD_SHA256, "战斗 HUD 参考图摘要不符")
        im = cv2.imdecode(np.frombuffer(data, np.uint8), 0)
        require(im is not None and im.shape == (720, 1280), "战斗 HUD 参考图不可用")
        refs["hud"] = {k: im[y:y2, x:x2].copy() for k, (x, y, x2, y2) in HUD_BOXES.items()}
    if stage == "3-1":
        data = (RUNS / TITLE31_FILE).read_bytes()
        require(hashlib.sha256(data).hexdigest() == TITLE31_SHA256, "3-1 标题参考图摘要不符")
        im = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
        require(im is not None and im.shape == (720, 1280), "3-1 标题参考图不可用")
        refs["title31"] = [im[y:v, x:u].copy() for x, y, u, v in TITLE31_BOXES]
    return refs


@dataclass(frozen=True)
class Cue:
    t: float
    kind: str
    badges: int | None = None


def _match(region, template):
    gray = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
    return float(cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED).max())


def _battle_hud(im, hud):
    """Require both corners and three of four battle icons across top and bottom."""

    def matches(key):
        x, y, x2, y2 = HUD_BOXES[key]
        return _match(im[y:y2, x:x2], hud[key]) > 0.80

    return (
        matches("gear")
        and matches("pause")
        and sum(matches(k) for k in ("enemy", "tower", "cost", "remaining")) >= 3
    )


def classify(im, t, refs):
    # Prefer direct evidence from the ribbon. Never infer a battle from adjacent frames.
    if _match(im[51:72, 602:677], refs["battle"]) > 0.8:
        return Cue(t, "battle")
    if im[::16, ::16].mean() < 5:
        return Cue(t, "black")
    if _match(im[166:268, 40:370], refs["settlement"]) > 0.76:
        counts = [
            cv2.countNonZero(cv2.inRange(im[286:366, x : x + 62], (211, 156, 0), (255, 255, 129)))
            for x in (67, 142, 217)
        ]
        lit = [n >= 1000 for n in counts]
        stars = sum(lit) if lit == sorted(lit, reverse=True) else None
        return Cue(t, "settlement", stars)
    if _match(im[310:425, 119:417], refs["failed"]) > 0.89:
        return Cue(t, "failed")
    if _match(im[419:627, 1034:1167], refs["formation"]) > 0.86:
        return Cue(t, "formation")
    if _match(im[281:320, 547:733], refs["loading"]) > 0.54:
        return Cue(t, "loading")
    if "hud" in refs and _battle_hud(im, refs["hud"]):
        return Cue(t, "battle")
    if "title31" in refs and all(
        _match(im[y:v, x:u], patch) >= 0.975
        for (x, y, u, v), patch in zip(TITLE31_BOXES, refs["title31"], strict=True)
    ):
        return Cue(t, "loading")
    return Cue(t, "other")


def analyze(cues, primary=True, *, privacy_abort=False):
    """Require recognizable start, transition, and ending; no extrapolation over unknown UI."""
    require(len(cues) >= 2, "录像为空或不足两帧")
    require(all(math.isfinite(c.t) and c.t >= 0 for c in cues), "无效时间戳")
    require(all(a.t < b.t for a, b in zip(cues, cues[1:])), "视频时间戳重复或回退")
    battle = [i for i, c in enumerate(cues) if c.kind == "battle"]
    terminal = [i for i, c in enumerate(cues) if c.kind in {"settlement", "failed"}]
    require(bool(battle), "未确认演习中画面")
    first, last = battle[0], battle[-1]
    if privacy_abort:
        # A partial result can lead to a private screen. Only retain the first
        # contiguous span of practice; never resume after a missing HUD.
        require(primary, "中断局不允许续片")
        stop = next((i for i in range(first + 1, len(cues)) if cues[i].kind != "battle"), len(cues))
        prefix = analyze(cues[:stop])
        cutoff = math.floor((cues[stop - 1].t - 1) * 1000) / 1000
        require(cutoff > cues[first].t, "没有足够的清晰战斗帧用于安全遮盖")
        prefix.update(cutoff_s=cutoff, full_black=True)
        return prefix
    if primary:
        require(cues[0].kind == "formation", "片头不是已确认的演习编队")
        require(any(c.kind == "loading" for c in cues[:first]), "缺少关卡载入界面")
    else:
        require(first == 0, "续片未从可匹配的战斗开始")
    require(not any(c.kind in {"formation", "loading"} for c in cues[last + 1 :]), "疑似离开战斗")
    # Short fades are expected; a sustained unrelated screen must not be shared.
    unknown = None
    for c in cues:
        if c.kind == "other":
            unknown = c.t if unknown is None else unknown
            require(c.t - unknown < 2.5, "出现持续的未知界面")
        else:
            unknown = None
    require(all(c.kind == "battle" for c in cues[first:last]), "战斗中出现未知界面，需复核")
    status = "battle"
    cutoff = None
    stars = None
    star_frame = None
    dark = next((i for i in range(last + 1, len(cues)) if cues[i].kind == "black"), None)
    if terminal:
        begin = terminal[0]
        status = cues[begin].kind
        require(begin > last and all(c.kind == status for c in cues[begin:]), "结尾状态不一致")
        require(len(terminal) >= 2, "结算或失败画面不足两帧")
        if status == "settlement":
            # Start one second before losing the HUD, no later than the black frame.
            cutoff = round(max(0.0, cues[last + 1].t - 1.0), 6)
            n = cues[-1].badges
            if n in (1, 2, 3):
                stable = next((i + 1 for i in reversed(terminal) if cues[i].badges != n), begin)
                if cues[-1].t - cues[stable].t >= 0.45:
                    stars, star_frame = n, stable
        else:
            require(dark is None, "失败画面前出现黑屏，需人工复核")
    elif cues[-1].kind == "black":
        status = "transition"
        cutoff = round(max(0.0, cues[last + 1].t - 1.0), 6)
    else:
        require(last == len(cues) - 1, "最后画面无法判断")

    def time_at(i):
        return None if i is None else round(cues[i].t, 6)

    return dict(
        first_hud_s=time_at(first),
        last_hud_s=time_at(last),
        black_transition_pts_s=time_at(dark),
        terminal=status,
        first_terminal_pts_s=time_at(terminal[0] if terminal else None),
        first_settlement_pts_s=time_at(terminal[0] if status == "settlement" else None),
        stable_badges=stars,
        stable_badges_from_s=time_at(star_frame),
        cutoff_s=cutoff,
    )


def scan(path, refs, primary, offset=None, *, privacy_abort=False):
    """Decode once with a single decoder thread. Keep only small overlap samples."""
    cap = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 1])
    cues, samples = [], []
    try:
        require(
            cap.isOpened() and (cap.get(3), cap.get(4)) == (1280, 720), "需要可读取的 720P 原片"
        )
        count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        while cap.grab():
            t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
            ok, frame = cap.retrieve()
            require(ok and frame.shape == (720, 1280, 3), "视频中途解码失败")
            cue = classify(frame, t, refs)
            if offset is not None and cue.kind == "battle" and offset - 1.5 <= t <= offset + 30:
                if primary or not samples or samples[-1][0] + 2 <= t:
                    samples.append((t, cv2.resize(frame, (96, 54), interpolation=cv2.INTER_AREA)))
            cues.append(cue)
        require(len(cues) == count and count > 0, "容器登记的帧数与实际解码不一致")
    finally:
        cap.release()
    return analyze(cues, primary, privacy_abort=privacy_abort), [c.t for c in cues], samples


def align(main, extra, offset):
    pairs = []
    for t, thumb in extra:
        candidates = [
            (float(cv2.absdiff(thumb, img).mean()), s)
            for s, img in main
            if abs(s - t - offset) < 1.5
        ]
        if candidates:
            distance, s = min(candidates)
            if distance < 6:
                pairs.append((s - t, round(s, 6), round(t, 6), round(distance, 3)))
    require(len(pairs) >= 2, "两段录像缺少可核对的重叠战斗画面")
    measured = median(p[0] for p in pairs)
    good = [p for p in pairs if abs(p[0] - measured) < 0.18]
    require(len(good) >= max(2, len(pairs) * 0.65), "续片的时间偏移不稳定")
    return dict(
        request_offset_s=round(offset, 6),
        measured_offset_s=round(measured, 6),
        pairs=[dict(trial_pts_s=s, continuation_pts_s=t, mae_96x54=d) for _, s, t, d in good],
    )


def _read_events(file):
    events = [json.loads(x) for x in file.read_text(encoding="utf-8-sig").splitlines() if x.strip()]

    def only(name):
        entries = [e for e in events if e["event"] == name]
        require(len(entries) == 1, f"事件 {name} 缺失或重复")
        return entries[0]

    setup, record, end = map(only, ("setup", "recording", "end"))
    require(
        record["t_ms"] < end["t_ms"]
        and (not end.get("video") or end["video"] == record.get("video")),
        "录像与日志不一致",
    )
    require(
        sum(e["event"] == "dispatch" and e.get("reason") == "one_practice" for e in events) == 1,
        "缺少唯一的演习启动事件",
    )
    outcomes = {e["event"] for e in events if e["event"] in {"settlement", "failed", "timeout"}}
    require(not {"settlement", "failed"} <= outcomes, "胜负记录冲突")
    if any(e["event"] == "abort" for e in events) and not outcomes & {"settlement", "failed"}:
        title, abort = only("result_title"), only("abort")
        require(
            record["t_ms"] < title["t_ms"] <= abort["t_ms"] <= end["t_ms"], "中断和结算标题时序异常"
        )
        outcomes.update({"abort", "result_title"})
    return setup, record, outcomes


def _remux(source, out, times):
    # Failed or confidently identified in-progress battle. No new pixel encoding needed.
    subprocess.run(
        [
            ffmpeg(),
            "-nostdin",
            "-v",
            "error",
            "-n",
            "-threads",
            "1",
            "-i",
            str(source),
            "-map",
            "0:v:0",
            "-an",
            "-sn",
            "-dn",
            "-map_metadata",
            "-1",
            "-map_metadata:s:v",
            "-1",
            "-map_chapters",
            "-1",
            "-c:v",
            "copy",
            "-bsf:v",
            "filter_units=remove_types=6",
            "-fflags",
            "+bitexact",
            "-movflags",
            "+faststart",
            str(out),
        ],
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    observed = timeline(out)
    require(
        len(times) == len(observed) and all(abs(a - b) < 0.0001 for a, b in zip(times, observed)),
        "复用视频轨后时间轴不符",
    )


def export(private, output, events=None):
    private, output = Path(private).resolve(), Path(output).resolve()
    require(private != output, "输出目录必须与原片目录分离")
    if events is None:
        events = output / "events.jsonl"
        if not events.exists():
            events = private / "events.jsonl"
    log = Path(events)
    log_sha = digest(log)
    setup, record, outcomes = _read_events(log)
    privacy_abort = "abort" in outcomes
    require(
        not any((output / n).exists() for n in ("video.json", "trial.mp4", "continuation.mp4")),
        "输出已存在，不覆盖旧录像或索引",
    )
    refs = templates(setup.get("stage"))
    backup = private / "backup.mp4"
    offset = None
    if backup.is_file() and not privacy_abort:
        extra = json.loads((private / "backup.json").read_text(encoding="utf-8-sig"))
        offset = (
            datetime.fromisoformat(extra["utc"]) - datetime.fromisoformat(record["utc"])
        ).total_seconds()
        require(offset > 0, "续片时间无效")
    jobs = []

    def add(file, name, utc, base, primary):
        original = digest(file)
        if primary and setup.get("group_trial"):
            source_record = log.with_name("recording.json")
            expected = json.loads(source_record.read_text(encoding="utf-8-sig"))
            require(expected["source_sha256"] == original, "登记录像与原片摘要不符")
        status, times, images = scan(
            file, refs, primary, offset if primary else 0, privacy_abort=privacy_abort
        )
        if privacy_abort:
            require(
                status.get("full_black")
                and status["terminal"] == "battle"
                and status["cutoff_s"] is not None,
                "中断录像必须整屏遮盖",
            )
        clip = dict(
            filename=name,
            capture_request_utc=utc,
            source_sha256=original,
            source_bytes=file.stat().st_size,
            frames=len(times),
            first_pts_s=round(times[0], 6),
            last_pts_s=round(times[-1], 6),
            max_pts_gap_s=round(max(b - a for a, b in zip(times, times[1:])), 6),
            start_s=round(base + times[0], 6),
            end_s=round(base + times[-1], 6),
            **status,
        )
        jobs.append((file, times, clip))
        return images

    main = add(private / "raw.mp4", "trial.mp4", record["utc"], 0, True)
    sync = None
    primary = jobs[0][2]
    if offset is not None and (
        primary["terminal"] in {"battle", "transition"}
        or (primary["terminal"] == "settlement" and primary["stable_badges"] is None)
    ):
        second = add(backup, "continuation.mp4", extra["utc"], offset, False)
        if primary["terminal"] == "settlement":
            require(jobs[1][2]["terminal"] == "settlement", "主片和续片结算冲突")
        sync = align(main, second, offset)
        shifted = sync["measured_offset_s"]
        second_clip = jobs[1][2]
        second_clip.update(start_s=shifted, end_s=round(shifted + second_clip["last_pts_s"], 6))
        sync["estimated_overlap_s"] = round(jobs[0][2]["end_s"] - shifted, 6)
        require(second_clip["end_s"] > jobs[0][2]["end_s"], "续片未覆盖主片之后的画面")
    terminal = jobs[-1][2]["terminal"]
    require(terminal != "transition", "片尾黑屏，无可确认的结算")
    require(
        (privacy_abort and terminal == "battle")
        or terminal in outcomes
        or ("timeout" in outcomes and not (outcomes & {"settlement", "failed"})),
        "录像结尾与日志不一致",
    )
    report = dict(
        stage=setup.get("stage"),
        slot=setup.get("slot"),
        group=setup.get("group"),
        group_trial=bool(setup.get("group_trial")),
        mode=setup.get("mode"),
        events_sha256=log_sha,
        log_outcomes=sorted(outcomes),
        terminal=terminal,
        covers_formation_to_result=terminal in {"settlement", "failed"},
        stable_badges=jobs[-1][2]["stable_badges"],
        source_backup_present=backup.is_file(),
        synchronization=sync,
        video=dict(
            frame_origin=0,
            time_base="seconds, start/end relative to primary",
            size=[1280, 720],
            retained_xywh=[0, 0, 0, 0] if privacy_abort else [0, 46, 400, 346],
            audio_streams=0,
            source_metadata_removed=True,
        ),
        clips=[c for _, _, c in jobs],
    )
    if privacy_abort:
        report["privacy_abort"] = True
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output, prefix=".checked-") as scratch:
        root = Path(scratch)
        for source, times, clip in jobs:
            file = root / clip["filename"]
            if clip["cutoff_s"] is None:
                _remux(source, file, times)
                clip.update(masked_frames=0)
            else:
                stats = redact(
                    source, file, clip["cutoff_s"], times=times, full_black=privacy_abort
                )
                count = stats["masked_frames"]
                require(count > 0, "未遮盖结算")
                if privacy_abort:
                    require(
                        stats["peak_bgr_outside_crop"] == 0 and stats["crop_xywh"] == [0, 0, 0, 0],
                        "中断后存在未完全遮盖的像素",
                    )
                clip.update(
                    masked_frames=count,
                    first_mask_frame=len(times) - count,
                    first_mask_pts_s=round(times[-count], 6),
                    mask_checked=True,
                    peak_bgr_outside_crop=stats["peak_bgr_outside_crop"],
                )
            require(digest(source) == clip["source_sha256"], "原片在处理时变动")
            clip.update(
                sha256=digest(file),
                bytes=file.stat().st_size,
                frames_and_pts_checked_against_source=True,
            )
        require(digest(log) == log_sha, "日志在核验期间变动")
        (root / "video.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        for name in [x["filename"] for x in report["clips"]] + ["video.json"]:
            if os.name == "nt":
                (root / name).rename(output / name)
            else:
                os.link(root / name, output / name)
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("private", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--events", type=Path)
    args = p.parse_args()
    cv2.setNumThreads(1)
    try:
        print(json.dumps(export(args.private, args.output, args.events), ensure_ascii=False))
    except (ValueError, KeyError, OSError, cv2.error, subprocess.CalledProcessError) as exc:
        p.exit(1, f"未通过录像核验：{exc}\n")


if __name__ == "__main__":
    main()
