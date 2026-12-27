"""Recheck the single supervised 1-7 run from local files. Never opens the device."""

import hashlib
import json
from datetime import datetime
from pathlib import Path
from statistics import mean

import cv2
import numpy as np

from ark import film, hud, landing, ld9, paircheck, real_digits, roster
from ark.connection import CN
from ark.ld9 import read
from ark.verify import require

RECORDS = {
    "late/records.jsonl": "7900f399eff5967a3df77a8142f0dafa822c6a423617f15b0b5be380d922ef5f",
    "result/records.jsonl": "b93142461c1db7bcaeb257d6ef90b4b135d79c8d6f7bd9c8ec2d985f733a31a7",
    "result/recognition.json": "d325bd0333f4e40d6d2cb491721c3c0bb81cdf7e24b4d66711e58f4a2cc8dd26",
    "recorded-source.txt": "d2a70489fedd2535150348f039e4446937ff672872cf41a6062aa416214d9d6c",
}


def checked(path, digest):
    with path.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == digest, f"摘要不符 {path.name}")
    return path


def picture(path, name, digest):
    require(Path(name).name == name and name.endswith(".png"), "图像路径不符")
    data = checked(path / name, digest).read_bytes()
    im = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    require(im is not None, "解码失败")
    return im


def badges(im):
    """Corroborate the reviewed three cyan badges in this exact settlement crop only."""
    require(im.shape == (346, 400, 3), "结算截图尺寸变化")
    counts = [
        cv2.countNonZero(cv2.inRange(im[240:310, x - 30 : x + 30], (180, 130, 0), (255, 255, 130)))
        for x in [100, 173, 246]
    ]
    require(all(850 < c < 3000 for c in counts), "结算标记缺失或被覆盖")
    return counts


def ending(folder, after):
    for relative, digest in RECORDS.items():
        checked(folder / relative, digest)
    rows = []
    evidence = []
    for sub in ("late", "result"):
        rows = [
            json.loads(s)
            for s in (folder / sub / "records.jsonl").read_text(encoding="utf8").splitlines()
        ]
        require(len(rows) == 2, "尾段记录不全")
        for row in rows:
            t = datetime.fromisoformat(row["utc"])
            require(t > after and row["package"] == CN, "时序或客户端不符")
            after = t
            im = picture(folder / sub, row["image"], row["sha256"])
            if sub == "result":
                require(row["crop_xywh"] == [0, 46, 400, 346], "裁剪区域不符")
                evidence.append(badges(im))
            else:
                require(im.shape == (720, 1280, 3), "尾段图像尺寸不符")
    trace = read(folder / "result/recognition.json")
    require(
        trace["image_sha256"] == rows[0]["sha256"]
        and trace["result"]["phase"] == "settlement"
        and trace["result"]["can_deploy"] is False
        and trace["actions"] == 0,
        "结算观测不符",
    )
    return dict(
        phase="settlement",
        badge_pixels=evidence,
        reviewed_stars=3,
        full_video=False,
        note="关卡与三星由结算截图目视复核。颜色检测限本次裁剪，录像未覆盖结算。",
    )


def decisions(events, frames, steps):
    chosen = []
    total = 0
    previous = 0
    rows = [e for e in events if e["event"] == "decision"]
    for e, step in zip(rows, steps, strict=True):
        trace = e["trace"]
        usage = trace["roles"]["planner"]["usage"]
        pic = frames[e["image"]]
        require(
            e["image"] == step["decision"] and pic["sha256"] == trace["image_sha256"], "决策图错配"
        )
        require(
            previous
            < pic["t_ms"]
            < e["t_ms"]
            < frames[step["before"]]["t_ms"]
            < step["feedback_ms"],
            "决策与反馈时序不符",
        )
        previous = step["feedback_ms"]
        context = e["context"]
        digest = hashlib.sha256(json.dumps(context, ensure_ascii=False).encode()).hexdigest()
        require(
            context["dispatched"] == chosen and trace["context_sha256"] == digest, "决策上下文不符"
        )
        index = e["response"]["pick"]
        require(1 <= index <= len(context["choices"]), "候选越界")
        chosen.append(context["choices"][index - 1])
        require(
            usage["model"] == trace["model"] == "deepseek-flash"
            and trace["calls"] == 1
            and usage["prompt_tokens"] * 2 + usage["completion_tokens"] * 8
            == usage["cost_micro_cny"]
            == trace["cost_micro_cny"],
            "调用或估价不符",
        )
        total += trace["cost_micro_cny"]
    last = events[-1]
    require(
        last["event"] == "end"
        and last["dispatched"] == chosen
        and last["api_micro"] == total
        and last["api_calls"] == len(rows) == 4,
        "记录与已选动作不一致",
    )
    return total


def check_trial(root=Path("runs")):
    source = root / "ark-17-pilot"
    movie = root / "ark-film"
    checked(source / "trial.mp4", film.VIDEO_SHA)
    log = checked(source / "events.jsonl", film.LOG_SHA)
    events = list(map(json.loads, log.read_text(encoding="utf8").splitlines()))
    frames = {e["image"]: e for e in events if e["event"] == "frame"}
    require(len(frames) == 49, "原始帧数异常")
    for name, e in frames.items():
        require(Path(name).name == name, "路径异常")
        checked(source / name, e["sha256"])
    team = roster.review(root / "ark-roster2")
    require(team["image_sha256"] == events[0]["reference"], "编队不一致")
    report, _ = landing.analyze(source)
    require(report == read(root / "ark-landing/report.json"), "落点复算不符")
    price = decisions(events, frames, report["steps"])
    start, actions = film.gestures(events)
    index = read(movie / "index.json")
    require(
        index["events_sha256"] == film.LOG_SHA
        and index["video_sha256"] == film.VIDEO_SHA
        and index["recording_start_event_ms"] == start,
        "录像索引不符",
    )
    arrows = []
    for i, (act, entry, step) in enumerate(
        zip(actions, index["deployments"], report["steps"], strict=True)
    ):
        images = {}
        for phase, t in zip(film.PHASES, film.MARKS[i], strict=True):
            r = entry["frames"][phase]
            require(r["pts_ms"] == t, "选帧时刻不符")
            images[phase] = picture(movie, r["file"], r["sha256"])
        visual = film.visible(images, act["place"]["params"][2:4])
        require(
            visual == entry["visual"] and visual["observed_tile"] == step["observed_tile"],
            "两种落点证据冲突",
        )
        require(visual["drag_overlay"] and visual["arrow"] is not None, "缺少拖动或方向证据")
        arrows.append(visual["arrow"]["direction"] == act["requested_direction"])
    readings = hud.report(root / "ark-17-reading")
    require(readings == read(root / "ark-17-reading/summary.json"), "在场读数复算不符")
    pairs = paircheck.review(source, root / "ark-pairs")
    require(pairs == read(root / "ark-pairs/summary.json"), "同帧决策对照不符")
    metrics = real_digits.evaluate(source)["metrics"]
    require(metrics == read(root / "ark-real-digits/report.json")["metrics"], "本地读数复算不符")
    fps = [w["buffer_fps"] for w in ld9.review(root / "ark9-ready/battle")["windows"]]
    return dict(
        stage="1-7 暴君",
        mode="supervised-pilot",
        counts_toward_study=False,
        frames=len(frames),
        planner_calls=len(actions),
        planner_micro_cny=price,
        deployed=len(arrows),
        tile_matches=report["summary"]["matched"],
        arrow_matches=sum(arrows),
        estimate_fps=dict(windows=len(fps), low=min(fps), high=max(fps), mean=round(mean(fps), 3)),
        hud=readings["totals"],
        counterfactual_calls=pairs["calls"],
        digits=[metrics["correct"], metrics["n"]],
        settlement=ending(source, datetime.fromisoformat(events[-1]["utc"])),
    )


if __name__ == "__main__":
    print(json.dumps(check_trial(), ensure_ascii=False, indent=2))
