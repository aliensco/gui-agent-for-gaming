"""第二轮截图输入适配。直接调用第一轮冻结的测量、标签、三帧判断和统计。"""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

from . import practice_fusion as pf
from . import study
from .round2_verify import PLANS

FIRST_REPORT = "cf49c75fc0ef99cf60e083368c3364195c1ba7b5d6a96684a7bf40f8b8ad3d6f"
STAGES = {"1-7": "2-2", "1-8": "3-1", "2-1": "2-4"}
EXTRA = re.compile(r"([0-9]{3,})-(speed|retry)\.png")


def check_round(prior, hashes, stages):
    pf.require(prior["round"] == 1 and prior["protocol"] == pf.protocol(), "冻结算法或运行库已变化")
    mapped = {slot: STAGES[stage] for slot, stage in prior["stages"].items()}
    pf.require(mapped == stages, "与已登记的三关映射或局号不符")
    previous = prior["events_sha256"]
    pf.require(
        set(previous) == set(hashes) and set(previous.values()).isdisjoint(hashes.values()),
        "重复使用了首轮日志或缺少局号",
    )


def read_slot(folder, stage, events, ref):
    """Extend only the input vocabulary. Neither extra kind is a positive proxy."""
    frames = [i for i, e in enumerate(events) if e["event"] == "frame"]
    starts = [
        i
        for i, e in enumerate(events)
        if e["event"] == "dispatch" and e["reason"] == "one_practice"
    ]
    pf.require(len(starts) == 1, "需要唯一的演习启动事件")
    stop = next(
        (
            i
            for i, e in enumerate(events)
            if e["event"] in {"result_title", "settlement", "abort", "failed", "timeout", "end"}
        ),
        len(events),
    )
    rows = []
    selector = None
    for fid, i in enumerate(frames, 1):
        if i >= stop or (folder.name == "E1-E1" and fid >= 34):
            break
        e = events[i]
        name = e["image"]
        match = pf.PNG.fullmatch(name) or EXTRA.fullmatch(name)
        pf.require(match and int(match[1]) == fid, "帧序列或类型异常")
        kind = match[2]
        if kind == "settlement":
            break
        path = folder / name
        pf.require(path.resolve() == path, "拒绝重定向图像")
        raw = path.read_bytes()
        pf.require(pf.sha(raw) == e["sha256"], "登记截图摘要不符")
        features = pf.measure(cv2.imdecode(np.frombuffer(raw, np.uint8), 1), ref)
        before_next = min(frames[fid], stop) if fid < len(frames) else stop
        after = events[i + 1 : before_next]
        label, source, receipt = pf.proxy(kind, name, after, i < starts[0])
        if kind == "retry":
            if not after or after[0]["event"] != "direction_retry" or after[0]["image"] != name:
                selector = None
        elif kind != "feedback":
            selector = fid if source == "geometry" else None
        rows.append(
            dict(
                slot=folder.name,
                stage=stage,
                id=fid,
                image=name,
                t_ms=e["t_ms"],
                sha256=e["sha256"],
                kind=kind,
                proxy=label,
                label_source=source,
                receipt=receipt,
                selector_id=selector,
                **features,
            )
        )
    pf.require(rows, "没有可用截图")
    pf.fuse(rows)
    return rows


def experiment(root, frozen):
    root = Path(root).resolve()
    raw = Path(frozen).read_bytes()
    # The original report was written on Windows. Permit only the LF/CRLF
    # difference when reproducing the frozen JSON on another operating system.
    windows = raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    pf.require(pf.sha(windows) == FIRST_REPORT, "不是第一轮冻结的 report.json")
    pf.require(
        root.name == "round2c"
        and study._digest(study._json(study._unlock(root / "study.json"))) == PLANS["round2c"],
        "不是第二轮预登记的 28 局",
    )
    hashes, episodes = pf.index(root)
    stages = {slot: stage for slot, (stage, _) in episodes.items()}
    check_round(json.loads(raw), hashes, stages)
    pf.require(pf.sha((pf.baseline.SOURCE / pf.REF).read_bytes()) == pf.REF_SHA, "参考图变化")
    cv2.setNumThreads(1)
    ref = pf.baseline._reference(pf.REF)
    rows = []
    count = 0
    for slot, (stage, events) in episodes.items():
        count += sum(e["event"] == "frame" for e in events)
        rows.extend(read_slot(root / "runs" / slot, stage, events, ref))
    report = dict(
        round=2,
        protocol=pf.protocol(),
        first_report_sha256=pf.sha(raw),
        adapter_sha256=pf.sha(Path(__file__).read_bytes()),
        stage_mapping=STAGES,
        stages=stages,
        events_sha256=hashes,
        excluded=count - len(rows),
        summary=pf.summarize(rows),
        gestures=pf.gesture_counts(pf.by_gesture(rows)),
        extra_kinds=dict(Counter(r["kind"] for r in rows if r["kind"] in {"speed", "retry"})),
    )
    return rows, report


def save(out, rows, report):
    pf.save(out, rows, report)  # refuses any pre-existing output directory
    note = (
        "## 第二轮输入差异\n\n"
        "按原排程将 1-7、1-8、2-1 依次映射到 2-2、3-1、2-4。"
        "旧版列是第一轮 practice 对第二轮截图的离线复算，"
        "日志中的确认来自第二轮控制器，二者可能不一致。"
        "队伍、关卡和控制器发生变化，跨轮差异无法单独归因于识别算法。\n\n"
        f"新增 speed 帧 {report['extra_kinds'].get('speed', 0)} 张，"
        f"retry 帧 {report['extra_kinds'].get('retry', 0)} 张。"
        "两类帧保留在原始时间序列内，只计作无标签帧。"
        "有匹配重试记录时，补发后的回执仍归属于原选向。"
        "两轮使用相同的 E1-E1 截断位置。\n"
    )
    text = pf.markdown(report).replace("已被旧版确认", "已被当轮控制器确认")
    text = text.replace("该字段本身依赖旧版", "该字段本身依赖当轮控制器")
    text = text.replace("遇下一张非回执截图即结束", "匹配的重试截图不会切断该序列")
    (out / "report.md").write_text(text + "\n" + note, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--frozen", type=Path, required=True, help="第一轮 report.json")
    args = parser.parse_args()
    out = args.out.resolve()
    if out.exists() or any(
        out.is_relative_to(p.resolve())
        for p in (args.root, pf.REPO / "runs", pf.REPO / "data", args.frozen.parent)
    ):
        parser.error("请使用独立的新输出目录")
    try:
        rows, report = experiment(args.root, args.frozen)
        save(out, rows, report)
    except (OSError, ValueError, KeyError, TypeError, cv2.error) as exc:
        parser.exit(1, f"未通过复核：{exc}\n")
    print(json.dumps(report["summary"][:9], ensure_ascii=False))


if __name__ == "__main__":
    main()
