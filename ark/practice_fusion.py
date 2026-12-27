"""已归档演习截图的离线对照实验。只读 PNG 和日志，不产生任何游戏操作。"""

import argparse
import csv
import hashlib
import json
import re
from collections import Counter
from itertools import pairwise
from pathlib import Path

import cv2
import numpy as np

from ark import transfer_vision as baseline
from vision import images

REPO = Path(__file__).resolve().parents[1]
REF = "027-decision.png"
REF_SHA = "70e27e3164798c09169b10cdfa50dffe339f6348bb87a41f6273397052266e42"
HUD = {
    "gear": (53, 30, 105, 76),
    "pause": (1186, 37, 1233, 71),
    "enemy": (480, 8, 532, 49),
    "tower": (675, 11, 720, 48),
    "cost": (1161, 496, 1203, 538),
    "remaining": (1080, 551, 1212, 578),
}
TITLE = (602, 51, 677, 72)
GAP_MS = 8000
ANCHOR_MIN = 0.80
TITLE_MIN = 0.90
PNG = re.compile(
    r"([0-9]{3,})-(before|formation|transition|battle|view|pre-drop|selector|feedback|"
    r"no-placement|settlement|failure)\.png"
)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def protocol():
    """Freeze implementation and reference as well as thresholds before a second cohort."""
    return dict(
        code={
            Path(f).name: sha(Path(f).read_bytes())
            for f in (__file__, baseline.__file__, images.__file__)
        },
        reference=REF_SHA,
        max_neighbor_gap_ms=GAP_MS,
        anchor_ncc_gt=ANCHOR_MIN,
        title_ncc_ge=TITLE_MIN,
        opencv=cv2.__version__,
        numpy=np.__version__,
    )


def crop(im, box):
    x, y, x2, y2 = box
    return im[y:y2, x:x2]


def ncc(im, ref, box):
    a, b = (cv2.cvtColor(crop(pic, box), cv2.COLOR_BGR2GRAY) for pic in (im, ref))
    return float(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED).item())


def pause_iou(im, ref):
    scores = []
    for left, right in ((1185, 1208), (1208, 1234)):
        a, b = (p[35:73, left:right].min(axis=2) > 219 for p in (im, ref))
        scores.append(np.count_nonzero(a & b) / max(1, np.count_nonzero(a | b)))
    return min(scores)


def measure(im, ref):
    """Blind to stage, result, event type, slot and all label fields."""
    require(im is not None and im.shape == (720, 1280, 3), "只接受 1280×720 完整截图")
    old = bool(baseline.practice(im))
    sim = images.similarity(crop(im, TITLE), crop(ref, TITLE))
    pause = pause_iou(im, ref)
    require(old == (sim >= 0.90 and pause >= 0.85), "旧版条件已改变，需要重新设计拆分")
    scores = {k: ncc(im, ref, b) for k, b in HUD.items()}
    hits = {k for k, v in scores.items() if v > ANCHOR_MIN}
    hud = len(hits) >= 5 and {"gear", "pause"} <= hits
    reason = "+".join(k for k, bad in (("title", sim < 0.90), ("pause", pause < 0.85)) if bad)
    title = ncc(im, ref, TITLE)
    return dict(
        old=old,
        rejected_by=reason,
        title_sim=sim,
        pause_min_iou=pause,
        title_ncc=title,
        title_visible=title >= TITLE_MIN,
        **scores,
        hud=hud,
        single=old or hud,
    )


def fuse(rows):
    """Evaluate one slot at a time. No chaining, interpolation or cross-boundary support."""
    for i, row in enumerate(rows):
        context = False
        if 0 < i < len(rows) - 1:
            window = rows[i - 1 : i + 2]
            context = (
                all(r["hud"] for r in window)
                and all(
                    a["slot"] == b["slot"]
                    and b["id"] == a["id"] + 1
                    and 0 < b["t_ms"] - a["t_ms"] <= GAP_MS
                    for a, b in pairwise(window)
                )
                and len({r["sha256"] for r in window}) == 3
                and sum(r["title_visible"] for r in window) >= 2
            )
        row["fused"] = row["old"] or context
        row["added"] = context and not row["old"]


def proxy(kind, name, after, prestart):
    """Log-derived proxies. Neither action success nor the controller's practice flag is truth."""
    if kind in {"formation", "before"} and prestart:
        return "negative", "formation", ""
    if kind == "selector" and len(after) >= 2:
        geometry, gesture = after[:2]
        if (
            geometry["event"] == "geometry"
            and geometry["aligned"] is True
            and gesture["event"] == "dispatch"
            and gesture.get("kind") == "swipe"
            and gesture.get("frame") == name
            and gesture["reason"].startswith("direction-")
            and gesture["params"][:2] == geometry["requested"]
        ):
            return "positive", "geometry", ""
    if kind == "feedback" and after and after[0]["event"] == "receipt":
        r = after[0]
        require(r["image"] == name and type(r["ok"]) is bool, "回执与帧不匹配")
        before, now = r["before"]["slots"], r["after"]["slots"]
        supported = (
            r["absent"] is True
            and r["located"] is True
            and type(before) is int
            and type(now) is int
            and now == before - 1
        )
        state = "confirmed" if r["ok"] else "unconfirmed"
        return ("positive", "receipt", state) if supported else ("unknown", "", state)
    return "unknown", "", ""


def included(events, slot):
    """Filter *before* testing paths or reading pixels. Never evaluate private tails or crops."""
    frames = [i for i, e in enumerate(events) if e["event"] == "frame"]
    starts = [
        i
        for i, e in enumerate(events)
        if e["event"] == "dispatch" and e["reason"] == "one_practice"
    ]
    require(len(starts) == 1, "需有唯一演习启动事件")
    stop = next(
        (
            i
            for i, e in enumerate(events)
            if e["event"] in {"result_title", "settlement", "abort", "failed", "timeout", "end"}
        ),
        len(events),
    )
    for fid, i in enumerate(frames, 1):
        if i >= stop or (slot == "E1-E1" and fid >= 34):
            break
        e = events[i]
        match = PNG.fullmatch(e["image"])
        require(match and int(match[1]) == fid, "日志帧号或文件名异常")
        if match[2] == "settlement":
            break
        end = min(frames[fid], stop) if fid < len(frames) else stop
        yield fid, e, match[2], events[i + 1 : end], i < starts[0]


def read_slot(folder, stage, events, ref):
    slot = folder.name
    rows = []
    selector = None
    for fid, e, kind, after, prestart in included(events, slot):
        path = folder / e["image"]
        require(path.resolve() == path, "拒绝重定向截图")
        data = path.read_bytes()
        require(sha(data) == e["sha256"], f"{slot} 第 {fid} 帧摘要不匹配")
        features = measure(cv2.imdecode(np.frombuffer(data, np.uint8), 1), ref)
        label, source, receipt = proxy(kind, e["image"], after, prestart)
        if kind != "feedback":
            selector = fid if source == "geometry" else None
        rows.append(
            dict(
                slot=slot,
                stage=stage,
                id=fid,
                image=e["image"],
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
    require(bool(rows), "无可复核截图")
    fuse(rows)
    return rows


def by_gesture(rows):
    """One row per aligned direction dispatch, with its consecutive receipt frames."""
    groups = {}
    for r in rows:
        if r["selector_id"] is not None:
            groups.setdefault((r["slot"], r["selector_id"]), []).append(r)
    actions = []
    for (slot, fid), group in groups.items():
        selector = group[0]
        feedback = [r for r in group[1:] if r["receipt"]]
        supported = [r for r in feedback if r["label_source"] == "receipt" and r["added"]]
        confirmed = [r for r in feedback if r["receipt"] == "confirmed"]
        actions.append(
            dict(
                slot=slot,
                stage=selector["stage"],
                selector_id=fid,
                feedback_frames=len(feedback),
                extra_supported_frames=len(supported),
                first_extra_id=supported[0]["id"] if supported else None,
                confirmed_id=confirmed[0]["id"] if confirmed else None,
                status="confirmed" if confirmed else ("unconfirmed" if feedback else "missing"),
            )
        )
    return actions


def gesture_counts(actions):
    extra = [a for a in actions if a["extra_supported_frames"]]
    return dict(
        directions=len(actions),
        confirmed=sum(a["status"] == "confirmed" for a in actions),
        missing=sum(a["status"] == "missing" for a in actions),
        extra_supported_frames=sum(a["extra_supported_frames"] for a in extra),
        extra_directions=len(extra),
        later_confirmed=sum(
            a["confirmed_id"] is not None and a["confirmed_id"] > a["first_extra_id"] for a in extra
        ),
        still_unconfirmed=sum(a["status"] == "unconfirmed" for a in extra),
    )


def index(root):
    with (root / "schedule.csv").open(encoding="utf-8-sig", newline="") as f:
        entries = list(csv.DictReader(f))
    require(len(entries) == len({e["slot"] for e in entries}) == 28, "需要已结束的 28 个独立局号")
    hashes, episodes = {}, {}
    for row in entries:
        slot, stage = row["slot"], row["stage"]
        require(
            re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", slot)
            and re.fullmatch(r"[0-9]+-[0-9]+", stage),
            "非法局号或关卡",
        )
        folder = root / "runs" / slot
        require(folder.resolve() == folder, "拒绝重定向局目录")
        log, result = folder / "events.jsonl", folder / "result.json"
        require(log.resolve() == log and result.resolve() == result, "拒绝重定向登记文件")
        raw = log.read_bytes()
        r = json.loads(result.read_bytes())
        events = [json.loads(line) for line in raw.splitlines() if line.strip()]
        hashes[slot] = sha(raw)
        require(
            events[0]["event"] == "setup"
            and events[-1]["event"] == "end"
            and r["events_sha256"] == hashes[slot]
            and r["outcome"] == row["status"]
            and row["status"] in {"win", "loss", "interrupted"}
            and all(
                x["slot"] == slot and x["stage"] == stage and x["mode"] == "ark-adb"
                for x in (events[0], r)
            ),
            "登记局号、状态或日志摘要不匹配",
        )
        episodes[slot] = stage, events
    require(len(set(hashes.values())) == 28, "重复日志")
    return hashes, episodes


def check_frozen(report, hashes, stages):
    require(report["protocol"] == protocol(), "与第一轮冻结的代码、模板或运行库不一致")
    require(report["round"] == 1 and stages == report["stages"], "两轮局号或关卡不一致")
    prior = report["events_sha256"]
    require(
        set(prior) == set(hashes) and set(prior.values()).isdisjoint(hashes.values()),
        "两轮存在重复日志或局号不完整",
    )


def tally(rows):
    groups = Counter(r["rejected_by"] for r in rows)
    return dict(
        frames=len(rows),
        unique=len({r["sha256"] for r in rows}),
        old=sum(r["old"] for r in rows),
        single=sum(r["single"] for r in rows),
        fused=sum(r["fused"] for r in rows),
        added=sum(r["added"] for r in rows),
        added_slots=len({r["slot"] for r in rows if r["added"]}),
        title_only=groups["title"],
        pause_only=groups["pause"],
        both=groups["title+pause"],
    )


def summarize(rows):
    ans = []
    for stage in ["all", *sorted({r["stage"] for r in rows})]:
        group = [r for r in rows if stage == "all" or r["stage"] == stage]
        for label, field in [
            ("all", None),
            ("positive", "proxy"),
            ("geometry", "label_source"),
            ("receipt", "label_source"),
            ("negative", "proxy"),
            ("unknown", "proxy"),
            ("confirmed", "receipt"),
            ("unconfirmed", "receipt"),
            ("transition", "kind"),
        ]:
            sub = [r for r in group if not field or r[field] == label]
            ans.append(dict(stage=stage, subset=label, **tally(sub)))
    return ans


def markdown(report):
    labels = {
        "all": "全部",
        "positive": "代理正例",
        "geometry": "其中选向",
        "receipt": "其中部署回执",
        "negative": "编队负例",
        "unknown": "无标签",
        "confirmed": "回执已确认",
        "unconfirmed": "回执未确认",
        "transition": "转场记录",
    }
    summary = report["summary"]
    pos, neg, unknown = (
        next(s for s in summary if s["subset"] == k) for k in ("positive", "negative", "unknown")
    )
    gestures = report["gestures"]
    parts = [
        "# 演习场景离线复核",
        "",
        (
            "第一轮为探索性分析，已查看本轮画面并据此选择条件。"
            if report["round"] == 1
            else "第二轮沿用第一轮代码、模板和参数，两轮日志摘要无交集。"
        ),
        f"共 28 局。按采样帧计数，读取 {summary[0]['frames']} 张，"
        f"按 PNG 摘要去重后有 {summary[0]['unique']} 张。另有 {report['excluded']} 张因截帧范围排除。",
        "",
        "这里衡量的是离线场景覆盖，包含选向等不应继续部署的状态。"
        "旧版只接受可见标题和明亮暂停键，选向期间拒绝操作可能正是预期行为。"
        "增量不代表误操作减少、部署成功或通关率提高。",
        "",
        f"代理正例共有 {pos['frames']} 帧。旧版覆盖 {pos['old']} 帧，"
        f"单帧方案覆盖 {pos['single']} 帧，三帧方案覆盖 {pos['fused']} 帧。"
        f"三帧方案较旧版新增的画面中有 {unknown['added']} 帧无标签。"
        f"编队负例共 {neg['frames']} 帧，按摘要去重后仅 {neg['unique']} 帧。",
        "",
        "## 按方向派发去重",
        "",
        f"共有 {gestures['directions']} 次与几何证据绑定的方向派发。"
        f"其中 {gestures['confirmed']} 次在日志中获确认，"
        f"{gestures['missing']} 次没有后续回执记录。"
        f"三帧方案较旧版多识别 {gestures['extra_supported_frames']} 张具有部署迹象的回执，"
        f"对应 {gestures['extra_directions']} 次派发。"
        f"其中 {gestures['later_confirmed']} 次在后续回执中已被旧版确认，"
        f"{gestures['still_unconfirmed']} 次直到最后仍未获确认。"
        "这里将选向后的连续回执归到同一次派发，遇下一张非回执截图即结束。",
        "",
        "## 按帧和关卡统计",
        "",
        "|关卡|子集|帧数|旧版通过|加单帧 HUD|再加前后帧约束|较旧版增加|涉及局数|",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for s in summary:
        stage = "合计" if s["stage"] == "all" else s["stage"]
        parts.append(
            f"|{stage}|{labels[s['subset']]}|{s['frames']}|{s['old']}|"
            f"{s['single']}|{s['fused']}|{s['added']}|{s['added_slots']}|"
        )
    parts += [
        "",
        "## 旧版未通过的原因",
        "",
        "|关卡|代理正例|仅标题|仅暂停键|两项都未通过|",
        "|---|---:|---:|---:|---:|",
    ]
    for s in summary:
        if s["subset"] == "positive":
            stage = "合计" if s["stage"] == "all" else s["stage"]
            parts.append(f"|{stage}|{s['frames']}|{s['title_only']}|{s['pause_only']}|{s['both']}|")
    parts += [
        "",
        "标题模板相似度低于 0.90 或任一暂停竖线的亮白区域交并比低于 0.85，旧版就会拒绝。"
        "角色遮挡、选向框覆盖和整体变暗都可能拉低标题分数，日志无法区分这些原因。",
        "",
        "## 方法与标签边界",
        "",
        "- 两种方法共用先导局的 027-decision.png。单帧对照保留旧版通过帧，另收下 HUD 符合的帧。"
        "设置、暂停须同时命中，敌人、塔、费用、剩余部署数四项还须命中至少三项。"
        "采用固定坐标灰度归一化相关，阈值严格大于 0.80。",
        "- 最终方案保留旧版通过帧。新增帧必须与同局紧邻前后两张均满足 HUD 条件，"
        "三张内容摘要各异，帧号连续，两侧采样间隔各不超过 8 秒，至少两张标题灰度相关达到 0.90。"
        "需要未来截图，只用于离线复核，不向控制器提供授权。",
        "- 选向正例要求日志中选择框几何对齐，紧跟绑定该截图、起点一致的方向派发。"
        "部署回执正例要求同图卡片消失、落点可见且剩余部署数减少一。"
        "代理标签未以回执成功字段作判断，但上游采样和动作仍受旧控制器筛选。",
        "- 编队负例仅含演习启动前的两张编队截图。无标签包括普通观察和转场等，"
        "其中新增只能作为人工复核线索。缺少非演习战斗等高相似负例，不能由此报告真实准确率或误报率。",
        "- 回执已确认和未确认按日志 ok 分组，包含重复观察，不能按动作数相加。"
        "该字段本身依赖旧版，两个回执分组及转场分组与代理标签分组可能重叠。"
        "按帧统计会对重试较多的局赋予更大权重。",
        "- 只解码登记且核对摘要的完整 PNG。遇结算标题或终止事件即截断，另排除 E1-E1 第 034 帧起全部。"
        "没有读取录像、裁剪结算图、私有原片或其他未登记截图。",
        "",
        "frames.csv 提供逐帧分数及摘要，differences.csv 仅列单帧或最终判定有变化的行，"
        "gestures.csv 提供按方向派发去重的记录，summary.csv 提供按关卡的交叉统计，"
        "report.json 保存代码与事件摘要。",
    ]
    return "\n".join(parts) + "\n"


def experiment(root, frozen=None):
    root = Path(root).resolve()
    cv2.setNumThreads(1)
    hashes, episodes = index(root)
    stages = {slot: stage for slot, (stage, _) in episodes.items()}
    if frozen is not None:
        check_frozen(json.loads(Path(frozen).read_bytes()), hashes, stages)
    require(sha((baseline.SOURCE / REF).read_bytes()) == REF_SHA, "旧版先导参考图已改变")
    ref = baseline._reference(REF)
    rows = []
    total = 0
    for slot, (stage, events) in episodes.items():
        total += sum(e["event"] == "frame" for e in events)
        rows.extend(read_slot(root / "runs" / slot, stage, events, ref))
    report = dict(
        round=1 if frozen is None else 2,
        protocol=protocol(),
        events_sha256=hashes,
        stages=stages,
        excluded=total - len(rows),
        summary=summarize(rows),
        gestures=gesture_counts(by_gesture(rows)),
    )
    return rows, report


def save(out, rows, report):
    out.mkdir(parents=True, exist_ok=False)
    changes = [r for r in rows if r["single"] != r["old"] or r["added"]]
    gestures = by_gesture(rows)
    for name, records, columns in [
        ("frames", rows, rows[0]),
        ("differences", changes, rows[0]),
        (
            "gestures",
            gestures,
            (
                "slot",
                "stage",
                "selector_id",
                "feedback_frames",
                "extra_supported_frames",
                "first_extra_id",
                "confirmed_id",
                "status",
            ),
        ),
        ("summary", report["summary"], report["summary"][0]),
    ]:
        with (out / f"{name}.csv").open("x", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(columns))
            writer.writeheader()
            writer.writerows(records)
    (out / "report.md").write_text(markdown(report), encoding="utf-8")
    (out / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path, help="已归档 28 局实验根目录")
    p.add_argument("out", type=Path, help="新建输出目录，须位于原始记录以外")
    p.add_argument("--frozen", type=Path, help="第二轮传入第一轮 report.json")
    args = p.parse_args()
    out = args.out.resolve()
    if out.exists() or any(
        out.is_relative_to(x)
        for x in (
            args.root.resolve(),
            (REPO / "runs").resolve(),
            (REPO / "data").resolve(),
        )
    ):
        p.error("输出必须是独立的新目录，不能改动原实验或 runs、data")
    try:
        rows, report = experiment(args.root, args.frozen)
        save(out, rows, report)
    except (OSError, ValueError, KeyError, cv2.error) as e:
        p.exit(1, f"未通过复核：{e}\n")
    print(json.dumps(report["summary"][:9], ensure_ascii=False))


if __name__ == "__main__":
    main()
