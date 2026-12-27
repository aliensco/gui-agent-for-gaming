"""汇总独立迁移演习的本地证据。仅读日志、核对文件哈希，不解码录像。"""

import argparse
import hashlib
import html
import json
import os
import re
from datetime import datetime
from pathlib import Path
from statistics import median
from urllib.parse import quote

# 首次试验尚无 failed 事件。仅接受人工目视核实过的原始失败画面。
FAILURE_SHA = "96fa82f05ae235111a8caa62b9f93cc0f71bdd7fc67071be4cf4fe15ee588f41"
TAIL_FAILURE_SHA = "d5c7a0c95f67af4e02a7038c708b0f9826493b6c4e020dbb48676973f56701d1"
# 独立记录未包含两幅图的摘要。这里固定人工核对过的原图指纹，单独统计。
RESUME_IMAGES = {
    "check-resume.png": "e388b133897ffa54814412ad256964db220f47e856ca5683fde635c0174411bc",
    "after-resume.png": "dc10649cdbff9a9f813bd4b5fe40be9b3eab73bf380b0d49d51095db6489df60",
}
ROLES = {"spatial": "P", "resource": "E"}
TITLES = {"failed": "任务失败", "settlement": "行动结束", "unknown": "结果未知"}
DIRECTIONS = {"up": "上", "down": "下", "left": "左", "right": "右"}


def check(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def role_counts():
    return {k: dict(calls=0, known_usage=0, cost_micro_cny=0) for k in ROLES}


def star_pixels(path):
    """只读 400×346 结算裁剪。按从左至右的顺序检查三枚青色图标。"""
    from PIL import Image

    with Image.open(path, formats=("PNG",)) as image:
        check(image.size == (400, 346), "结算裁剪尺寸不符")
        pixels = image.convert("RGB").load()
        counts = []
        for cx in (100, 173, 246):
            count = 0
            for y in range(247, 304):
                for x in range(cx - 27, cx + 27):
                    r, g, b = pixels[x, y]
                    count += b >= 200 and g >= 170 and r <= 130 and b - r > 80 and g - r > 60
            counts.append(count)
    lit = [n >= 700 for n in counts]
    return dict(cyan_pixels=counts, visible=sum(lit) if lit == sorted(lit, reverse=True) else None)


def tail_log(folder, setup):
    log = folder / "tail/frames.jsonl"
    if not log.exists():
        return [], None
    raw = log.read_bytes()
    rows = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        file = entry["image"]
        stamp = entry["t_ms"]
        check(
            type(stamp) is int
            and stamp >= 0
            and (not rows or stamp > rows[-1]["t_ms"])
            and re.fullmatch(r"[a-z-]+", entry["phase"])
            and file == f"{stamp:06}-{entry['phase']}.png",
            "补充帧名称或时序不一致",
        )
        check(sha(folder / "tail" / file) == entry["sha256"], f"补充帧校验失败 {file}")
        delta = None
        if setup.get("utc") and entry.get("utc"):
            delta = round(
                1000
                * (
                    datetime.fromisoformat(entry["utc"]) - datetime.fromisoformat(setup["utc"])
                ).total_seconds()
            )
            check(
                delta >= 0 and (not rows or delta >= (rows[-1]["relative_to_setup_ms"] or 0)),
                "补充帧 UTC 时间异常",
            )
        rows.append(
            dict(
                image="tail/" + file,
                t_ms=stamp,
                utc=entry.get("utc"),
                relative_to_setup_ms=delta,
                gap_ms=stamp - rows[-1]["t_ms"] if rows else None,
                sha256=entry["sha256"],
                phase=entry["phase"],
                score=entry.get("score"),
                hud=entry.get("hud"),
            )
        )
    return rows, hashlib.sha256(raw).hexdigest()


def rating(folder, evidence, status):
    readings = [
        dict(image=file, **star_pixels(folder / file))
        for proof in evidence
        if proof["status"] == "settlement"
        for file in proof["images"]
    ]
    stars = None
    if status == "settlement" and len(readings) >= 2:
        previous, latest = [r["visible"] for r in readings[-2:]]
        if latest == 3 or (latest in (1, 2) and previous == latest):
            stars = latest
    return readings, stars


def supervised_resume(folder, decisions):
    path = folder / "intervention.json"
    if not path.is_file():
        check(not any((folder / k).exists() for k in RESUME_IMAGES), "补发截图缺少独立干预记录")
        return None
    raw = path.read_bytes()
    record = json.loads(raw)
    gesture = record["gesture"]
    check(
        record["event"] == "supervised-resume"
        and len(gesture) == 5
        and record["geometry"]["aligned"] is True
        and gesture[:2] == record["geometry"]["requested"],
        "干预记录与选向位置不符",
    )
    interrupted = [
        d
        for d in decisions
        if d["outcome"] == "输入停止"
        and len(d["gestures"]) == 1
        and d["gestures"][0]["params"][2:4] == gesture[:2]
    ]
    check(len(interrupted) == 1, "干预记录无法唯一关联中断的部署")
    decision = interrupted[0]
    check(
        decision["action"]["direction"] == "right"
        and gesture[0] < gesture[2]
        and gesture[1] == gesture[3],
        "补发方向与原始决策不符",
    )
    for name, digest in RESUME_IMAGES.items():
        check(sha(folder / name) == digest, f"干预截图与人工复核不符 {name}")
    return dict(
        event=record["event"],
        utc=record["utc"],
        gesture=gesture,
        operator=decision["action"]["operator"],
        decision_frame_id=decision["frame_id"],
        sha256=hashlib.sha256(raw).hexdigest(),
        images=RESUME_IMAGES,
        counted_as_auto_receipt=False,
    )


def verify_trace(trace, observation, frame, roles, completed):
    fid = observation["frame_id"]
    check(
        trace["frame_id"] == fid
        and trace["image_sha256"] == frame["sha256"]
        and trace["model"] == "deepseek-flash"
        and trace["group"] == "D"
        and trace["calls"] == 2
        and set(trace["roles"]) <= ROLES.keys(),
        "P/E 记录与输入图不符",
    )
    subtotal = 0
    for name in ROLES:
        roles[name]["calls"] += 1
        item = trace["roles"].get(name)
        if item is None:
            check(not completed, "决策缺失用量")
            continue
        usage = item["usage"]
        amount = usage["cost_micro_cny"]
        check(
            usage["model"] == trace["model"]
            and all(
                type(usage[k]) is int and usage[k] >= 0
                for k in ("prompt_tokens", "completion_tokens", "cost_micro_cny", "elapsed_ms")
            )
            and amount == 2 * usage["prompt_tokens"] + 8 * usage["completion_tokens"],
            "模型用量和费用不一致",
        )
        if completed or "answer" in item:
            check(item.get("answer", {}).get("frame_id") == fid, "角色回复帧号不符")
        roles[name]["known_usage"] += 1
        roles[name]["cost_micro_cny"] += amount
        subtotal += amount
    check(trace["cost_micro_cny"] == subtotal, "决策总费用不符")


def analyze(folder):
    folder = Path(folder)
    log = folder / "events.jsonl"
    raw = log.read_bytes()
    events = [json.loads(line) for line in raw.splitlines() if line.strip()]
    check(events and events[0]["event"] == "setup", "缺少试验信息")
    setup = events[0]
    check(
        setup["mode"] == "transfer-pilot"
        and setup["stage"] in ("1-6", "1-8")
        and setup["group_trial"] is False,
        "只支持 1-6、1-8 非分组演习",
    )
    frames = []
    decisions = []
    receipts = []
    confirmed = []
    stops = []
    gestures = []
    roles = role_counts()
    evidence = []
    notices = []
    last = -1
    pending = observation = current = active = recorded = end = None

    for event in events:
        kind, t = event["event"], event["t_ms"]
        check(type(t) is int and t >= last, "事件时间顺序不符")
        last = t
        if kind == "recording":
            check(recorded is None, "录像起点重复")
            recorded = t
        if kind == "frame":
            file = event["image"]
            check(
                re.fullmatch(r"[0-9]{3,}-[a-z0-9-]+\.png", file)
                and int(file.split("-")[0]) == len(frames) + 1,
                "帧文件名或顺序不符",
            )
            check(sha(folder / file) == event["sha256"], f"帧校验失败 {file}")
            current = dict(
                image=file,
                sha256=event["sha256"],
                t_ms=t,
                capture_ms=event["capture_ms"],
                gap_ms=t - frames[-1]["t_ms"] if frames else None,
                video_ms=t - recorded if recorded is not None else None,
            )
            frames.append(current)
            if setup["stage"] == "1-6" and current["sha256"] == FAILURE_SHA:
                evidence.append(dict(status="failed", source="人工核对原图", images=[file]))
        elif kind in ("battle", "view"):
            current["hud"] = event["hud"]
        elif kind == "observation":
            check(
                event["frame_id"] == len(frames)
                and event["image"] == current["image"]
                and event["board"]["frame_sha256"] == current["sha256"],
                "观察与原图未绑定",
            )
            observation = event
        elif kind in ("decision", "input_stop"):
            trace = event.get("trace", {})
            success = kind == "decision"
            if kind == "input_stop":
                stops.append(
                    dict(
                        t_ms=t, image=current["image"] if current else None, reason=event["reason"]
                    )
                )
            if success or trace.get("calls", 0):
                check(observation and observation["image"] == current["image"], "缺少对应观察帧")
                if success:
                    check(
                        event["image"] == current["image"]
                        and trace["ok"] is True
                        and trace["action"] == event["action"]
                        and event["action"]["frame_id"] == len(frames),
                        "决策动作与来源不符",
                    )
                verify_trace(trace, observation, current, roles, success)
                active = dict(
                    t_ms=t,
                    frame_id=len(frames),
                    image=current["image"],
                    video_ms=current["video_ms"],
                    image_sha256=current["sha256"],
                    image_bound=True,
                    observation_to_result_ms=t - observation["t_ms"],
                    decision_gap_ms=t - decisions[-1]["t_ms"] if decisions else None,
                    hud=observation["hud"],
                    ok=success,
                    action=event.get("action"),
                    roles=trace["roles"],
                    skill_sha256=trace.get("skills", {}),
                    context_sha256=trace.get("context_sha256"),
                    rejected=trace.get("rejected", []),
                    elapsed_ms=trace.get("elapsed_ms"),
                    cost_micro_cny=trace["cost_micro_cny"],
                    outcome="待核实" if success else "请求失败",
                    gestures=[],
                    feedback=[],
                )
                if success and event["action"]["type"] != "deploy":
                    active["outcome"] = "等待" if event["action"]["type"] == "wait" else "停止"
                decisions.append(active)
                observation = None
            elif active and active["outcome"] == "待核实":
                active["outcome"] = "输入停止"
        elif kind == "dispatch":
            check(pending is None and event["frame"] == current["image"], "手势未绑定最新帧")
            pending = dict(
                kind=event["kind"],
                reason=event["reason"],
                image=current["image"],
                t_ms=t,
                params=event["params"],
                returned_ms=None,
                video_ms=t - recorded if recorded is not None else None,
            )
            gestures.append(pending)
            if pending["kind"] == "swipe":
                check(
                    active and active["ok"] and active["action"]["type"] == "deploy", "无对应决策"
                )
                expected = (
                    "place-" + active["action"]["operator"],
                    "direction-" + active["action"]["direction"],
                )
                count = len(active["gestures"])
                check(count < 2 and expected[count] == pending["reason"], "手势与决策不匹配")
                active["gestures"].append(pending)
        elif kind == "returned":
            check(
                pending
                and pending["reason"] == event["reason"]
                and pending["kind"] == event["kind"],
                "动作返回与下发不匹配",
            )
            pending.update(returned_ms=t, elapsed_ms=t - pending["t_ms"])
            pending = None
        elif kind in ("no_placement", "stale"):
            check(active and event["action"] == active["action"], "拒绝动作与决策不符")
            if kind == "no_placement":
                active["outcome"] = "未放置"
            elif active["outcome"] == "待核实":
                active["outcome"] = "复检拒绝"
        elif kind == "receipt":
            check(
                active
                and event["action"] == active["action"]
                and event["image"] == current["image"]
                and event["action"] not in confirmed
                and len(active["gestures"]) == 2
                and pending is None,
                "回执无法关联完整动作",
            )
            check(type(event["ok"]) is bool, "回执标志必须为布尔值")
            if event["ok"]:
                check(
                    event["absent"] is True
                    and event["located"] is True
                    and event["after"]["slots"] == event["before"]["slots"] - 1,
                    "成功回执缺少证据",
                )
                confirmed.append(event["action"])
                active["outcome"] = "落地已确认"
                active["decision_to_receipt_ms"] = t - active["t_ms"]
            receipts.append(event)
            active["feedback"].append(event["image"])
            current["hud"] = event["after"]
        elif kind == "failed":
            if current and current["image"].endswith("-failure.png"):
                evidence.append(
                    dict(status="failed", source="失败模板与日志", images=[current["image"]])
                )
        elif kind == "settlement":
            if (
                event.get("count") == 2
                and len(frames) >= 2
                and all(f["image"].endswith("-settlement.png") for f in frames[-2:])
            ):
                evidence.append(
                    dict(
                        status="settlement",
                        source="连续两帧结算模板",
                        images=[f["image"] for f in frames[-2:]],
                    )
                )
        elif kind == "end":
            end = event
        elif kind in ("timeout", "guard_stop", "rejected"):
            notices.append(dict(event=kind, t_ms=t, reason=event.get("reason")))

    calls = sum(r["calls"] for r in roles.values())
    micro = sum(r["cost_micro_cny"] for r in roles.values())
    if end:
        check(
            end["api_calls"] == calls
            and end["api_micro"] == micro
            and end["dispatched"] == confirmed,
            "结束统计与逐项用量或成功回执不符",
        )
    video = folder / "trial.mp4"
    continuation = folder / "continuation.mp4"
    tail, tail_sha = tail_log(folder, setup)
    intervention = supervised_resume(folder, decisions)
    for entry in tail:
        if setup["stage"] == "1-8" and entry["sha256"] == TAIL_FAILURE_SHA:
            evidence.append(
                dict(status="failed", source="人工核对补采失败画面", images=[entry["image"]])
            )
            break
    if len(tail) >= 2 and all(
        x["phase"] == "settlement" and isinstance(x["score"], (int, float)) and x["score"] > 0.77
        for x in tail[-2:]
    ):
        evidence.append(
            dict(
                status="settlement",
                source="独立补采的连续两帧结算模板",
                images=[x["image"] for x in tail[-2:]],
            )
        )
    statuses = {x["status"] for x in evidence}
    status = next(iter(statuses)) if len(statuses) == 1 else "unknown"
    readings, stars = rating(folder, evidence, status)
    gaps = [row["gap_ms"] for row in frames[1:]]
    decision_gaps = [row["decision_gap_ms"] for row in decisions[1:]]
    return dict(
        run=folder.name,
        stage=setup["stage"],
        status=status,
        intervention=intervention,
        stars=stars,
        star_observations=readings,
        evidence=evidence,
        group_trial=False,
        log_sha256=hashlib.sha256(raw).hexdigest(),
        closed=end is not None,
        video_sha256=sha(video) if video.is_file() else None,
        continuation_sha256=sha(continuation) if continuation.is_file() else None,
        tail_log_sha256=tail_sha,
        tail_frames=tail,
        tail_frame_count=len(tail),
        recording_start_ms=recorded,
        last_event_ms=last,
        main_frame_count=len(frames),
        frame_count=len(frames) + len(tail),
        frame_hashes_verified=len(frames) + len(tail),
        max_frame_gap_ms=max(gaps, default=None),
        median_frame_gap_ms=median(gaps) if gaps else None,
        median_decision_gap_ms=median(decision_gaps) if decision_gaps else None,
        frames=frames,
        roles=roles,
        api_calls=calls,
        cost_micro_cny=micro,
        unknown_usage=calls - sum(r["known_usage"] for r in roles.values()),
        decisions=decisions,
        gestures=gestures,
        receipts=receipts,
        confirmed_count=len(confirmed),
        confirmed=confirmed,
        stops=stops,
        notices=notices,
    )


def seconds(ms):
    return f"{ms / 1000:.3f} s" if ms is not None else "—"


def esc(value):
    return html.escape(str(value), quote=True)


def cost(micro):
    return f"¥{micro / 1_000_000:.6f}"


def title(row):
    return TITLES[row["status"]] + (" · " + "★" * row["stars"] if row["stars"] else "")


def section(i, row, folder, out):
    root = quote(Path(os.path.relpath(folder, out)).as_posix()) + "/"

    def link(file, text=None):
        return (
            f'<a href="{root}{quote(file)}" target="_blank" rel="noopener">{esc(text or file)}</a>'
        )

    def seek(t):
        if not row["video_sha256"] or t is None or t < 0:
            return ""
        return f'<button data-id="v{i}" data-ms="{int(t)}">▶ {seconds(t)}</button>'

    def view(file):
        return f'<button data-id="p{i}" data-src="{root}{quote(file)}">{esc(file)}</button>'

    video = (
        f'<video id="v{i}" src="{root}trial.mp4" preload="none" controls playsinline></video>'
        if row["video_sha256"]
        else "<p>没有可供回放的 trial.mp4。</p>"
    )
    parts = [
        f'<section id="r{i}"><div class="title"><div><small>场次 {i:02d}　·　{esc(row["run"])}</small>'
        f'<h2>{row["stage"]}　<span class="{row["status"]}">{title(row)}</span></h2></div>'
        f"<div>{link('events.jsonl', '事件原文')}　"
        f"{link('trial.mp4', '打开录像 ↗') if row['video_sha256'] else ''}</div></div>"
    ]
    calls = "　".join(
        f"{ROLES[k]} {v['calls']} 次 · {cost(v['cost_micro_cny'])}" for k, v in row["roles"].items()
    )
    parts.append(
        f"<p>{calls}　｜　确认落地 {row['confirmed_count']} 次　｜　校验 {row['frame_count']} 帧"
        f"　｜　主日志最大相邻帧间隔 {seconds(row['max_frame_gap_ms'])}</p>"
    )
    if row["unknown_usage"]:
        parts.append(
            f'<p class="unknown">{row["unknown_usage"]} 次用量待核实，费用仅计已返回部分。</p>'
        )
    if not row["closed"]:
        parts.append('<p class="unknown">日志没有结束事件，统计来自现有记录。</p>')
    evidence = row["evidence"]
    if evidence:
        file = evidence[-1]["images"][-1]
    elif row["frames"]:
        file = row["frames"][-1]["image"]
    else:
        file = None
    parts.append(f'<div class="pair"><div>{video}</div><div>')
    if file:
        parts.append(
            f'<a href="{root}{quote(file)}" target="_blank" rel="noopener">'
            f'<img loading="lazy" id="p{i}" src="{root}{quote(file)}" alt="场次 {i} 截图"></a>'
            f'<small id="labelp{i}">{esc(file)}</small>'
        )
    parts.append("</div></div>")
    if row["intervention"]:
        extra = row["intervention"]
        parts.append(
            '<article><strong class="unknown">本局有额外干预 · 独立补发选向</strong>'
            f"<p>第 {extra['decision_frame_id']} 帧决策的{esc(extra['operator'])}在选向时中断。"
            "Codex 核图后单独补发向右的手势。两张截图独立于主日志，"
            "此操作不计入主程序的自动落地回执。</p>"
            f"<p>{link('intervention.json', '干预记录 ↗')}　"
            f"{view('check-resume.png')} {view('after-resume.png')}</p></article>"
        )
    if row["continuation_sha256"]:
        parts.append(
            f"<p>{link('continuation.mp4', '独立续录 ↗')}　与主录像有重叠，时长不能直接相加。</p>"
        )
    if row["tail_frames"]:
        parts.append(
            f"<p>独立补采 {row['tail_frame_count']} 帧，逐帧核对 SHA-256。"
            f"补采使用独立计时，可能与主记录重叠。{link('tail/frames.jsonl', '补采日志 ↗')}</p>"
        )
        parts.append(
            '<details><summary>查看补采时间和画面</summary><div class="scroll"><table>'
            "<tr><th>图片</th><th>补采时间</th><th>相邻间隔</th><th>距主日志起点</th><th>SHA-256 前缀</th></tr>"
        )
        for f in row["tail_frames"]:
            parts.append(
                f"<tr><td>{view(f['image'])}</td><td>{seconds(f['t_ms'])}</td>"
                f"<td>{seconds(f['gap_ms'])}</td><td>{seconds(f['relative_to_setup_ms'])}</td>"
                f"<td>{f['sha256'][:12]}</td></tr>"
            )
        parts.append("</table></div></details>")
    if row["star_observations"]:
        numbers = " → ".join(str(x["cyan_pixels"]) for x in row["star_observations"])
        stars = f"{row['stars']} 星" if row["stars"] else "尚未确认星数"
        parts.append(f"<p>三个评级区域的青色像素数　{numbers}　·　{stars}</p>")
    for proof in evidence:
        parts.append(
            f"<p>{esc(proof['source'])}　" + " ".join(view(f) for f in proof["images"]) + "</p>"
        )
    if row["status"] == "unknown":
        parts.append("<p>缺少一致的终局证据，最后留帧只供复查。</p>")
    for stop in row["stops"]:
        parts.append(
            f'<p class="unknown">输入停止 · {seconds(stop["t_ms"])}　'
            f"{esc(stop['reason'])}　{view(stop['image']) if stop['image'] else ''}</p>"
        )
    for note in row["notices"]:
        name = "主日志达到时限" if note["event"] == "timeout" else note["event"]
        parts.append(f"<p>{esc(name)} · {seconds(note['t_ms'])}　{esc(note['reason'] or '')}</p>")
    for item in row["decisions"]:
        action = item["action"] or {}
        if action.get("type") == "deploy":
            label = f"{action['operator']}　{action['tile']}　向{DIRECTIONS[action['direction']]}"
        else:
            label = "等待" if action.get("type") == "wait" else "停止"
        hud = item["hud"]
        parts.append(
            f'<article><div class="title"><b>#{item["frame_id"]:03}　{esc(label)}</b>'
            f"<strong>{esc(item['outcome'])}</strong></div><p>当前费用 {esc(hud.get('cost'))}"
            f"　剩余部署 {esc(hud.get('slots'))}　模型计时 {seconds(item['elapsed_ms'])}"
            f"　距上次决策 {seconds(item['decision_gap_ms'])}　"
            f"{cost(item['cost_micro_cny'])}</p>"
        )
        for role, tag in ROLES.items():
            reply = item["roles"].get(role, {})
            reason = reply.get("answer", {}).get("reason", "未取得有效理由")
            parts.append(f'<div class="reason"><b>{tag}</b><span>{esc(reason)}</span></div>')
        parts.append(f"<p>决策图　{view(item['image'])} {seek(item['video_ms'])}</p>")
        for cmd in item["gestures"]:
            name = "拖动" if cmd["reason"].startswith("place-") else "选向"
            parts.append(
                f"<p>{name}前　{view(cmd['image'])} {seek(cmd['video_ms'])}"
                f"　指令往返 {seconds(cmd.get('elapsed_ms'))}</p>"
            )
        if item["feedback"]:
            parts.append(
                "<p>回执图　"
                + " ".join(view(f) for f in item["feedback"])
                + f"　决策至确认 {seconds(item.get('decision_to_receipt_ms'))}</p>"
            )
        parts.append("</article>")
    parts.append(
        '<details><summary>展开主日志已校验帧与相邻时间</summary><div class="scroll"><table><thead>'
        "<tr><th>原图</th><th>事件时间</th><th>相邻间隔</th><th>采集用时</th><th>录像定位</th>"
        "<th>SHA-256 前缀</th></tr></thead><tbody>"
    )
    for frame in row["frames"]:
        parts.append(
            f"<tr><td>{link(frame['image'])}</td><td>{seconds(frame['t_ms'])}</td>"
            f"<td>{seconds(frame['gap_ms'])}</td><td>{seconds(frame['capture_ms'])}</td>"
            f"<td>{seek(frame['video_ms'])}</td><td>{frame['sha256'][:12]}</td></tr>"
        )
    parts.append("</tbody></table></div></details></section>")
    return "".join(parts)


PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>明日方舟 · 跨关卡演习复核</title>
<style>
:root{color-scheme:dark}*{box-sizing:border-box}body{margin:0;background:linear-gradient(145deg,#182d3a,transparent 550px),#0b1118;
font:15px/1.65 system-ui,"Microsoft YaHei",sans-serif;color:#e7eff5;font-variant-numeric:tabular-nums}
main{max-width:1250px;margin:auto;padding:32px 4vw 70px}h1,h2,p{margin:6px 0}h1{font-size:clamp(26px,4vw,40px)}
small,p{color:#adc3d0}a,strong,.settlement,.reason b{color:#83eed2}a{text-underline-offset:4px}
.unknown{color:#ffd089}.failed{color:#ff9386}section{padding-top:24px;border-top:1px solid #334653;margin-top:30px}
.title{display:flex;gap:12px;align-items:center;justify-content:space-between;flex-wrap:wrap}.pair{display:grid;gap:12px;
grid-template-columns:1.35fr 1fr;margin:15px 0}.pair div{background:#070b0f;border-radius:10px;display:grid;place-items:center;
overflow:hidden;position:relative}.pair small{position:absolute;bottom:6px;left:6px;padding:3px 9px;background:#001420e0;color:white}
video,img{width:100%;display:block;object-fit:contain;max-height:400px}video{aspect-ratio:16/9}.pair a{width:100%}
article,.scroll{background:#121e29;border:1px solid #263745;border-radius:10px;margin-top:14px;padding:17px}
article .title{font-size:17px}.reason{display:flex;gap:12px;margin:8px 0}.reason b{width:18px}
button{font:inherit;font-size:14px;cursor:pointer;color:#d0ebff;border:1px solid #365062;border-radius:6px;
padding:3px 9px;background:#1e3344}button:hover{background:#355567}summary{cursor:pointer;margin:18px 0;color:#83eed2}
.scroll{overflow:auto;padding:6px 14px}table{width:100%;text-align:left;border-collapse:collapse;white-space:nowrap}
th,td{padding:9px 12px;border-bottom:1px solid #283c4c}th{color:#aac0cf;font-size:13px}
@media(max-width:700px){.pair{grid-template-columns:1fr}main{padding:20px 12px}article{padding:12px}}
</style><main><small>明日方舟　/　多模态 GUI Agent</small><h1>跨关卡演习复核</h1>
<p>人工预设地形候选。P 负责空间提案，E 负责资源排序。程序合并同帧决策，复检后下发 ADB 手势。
只统计有落地证据的部署，独立补测不并入 A–F 分组实验。</p>
<p>点击场次查看详情，点击文件名切换截图，点击 ▶ 定位到事件前约一秒。
时间按主机记录减去录屏开始时间估算，可能与视频画面有偏差。原始记录见 <a href="summary.json">汇总 JSON</a>。</p>
<div class="scroll"><table><thead><tr><th>场次</th><th>关卡</th><th>终局证据</th><th>决策轮次</th>
<th>调用次数</th><th>确认落地</th><th>已知估算费用</th><th>已核对帧</th></tr></thead><tbody>"""

SCRIPT = """</main><script>
document.addEventListener('click',e=>{
 const b=e.target.closest('button[data-id]');if(!b)return;
 const item=document.getElementById(b.dataset.id);
 item.scrollIntoView({block:'center'});
 if(b.dataset.src){
   item.src=b.dataset.src;item.parentElement.href=b.dataset.src;
   document.getElementById('label'+item.id).textContent=b.textContent;
 }else{
   for(const other of document.querySelectorAll('video'))if(other!==item)other.pause();
   item.currentTime=Math.max(0,Number(b.dataset.ms)/1000-1);
   item.play().catch(()=>{item.controls=true});
 }
});
</script></html>"""


def build(folders, out):
    folders = [Path(path) for path in folders]
    out = Path(out)
    check(folders and len({p.resolve() for p in folders}) == len(folders), "请提供不重复的场次目录")
    rows = [analyze(f) for f in folders]
    summary = dict(
        note="单场次独立补测。核对截图、日志绑定和用量。录像只计算文件摘要，未解码。结算图按三个固定区域的青色像素统计星数。",
        trials=rows,
        totals={
            k: sum(r[k] for r in rows)
            for k in (
                "frame_count",
                "api_calls",
                "cost_micro_cny",
                "confirmed_count",
                "unknown_usage",
            )
        },
    )
    totals = summary["totals"]
    parts = [PAGE]
    for i, r in enumerate(rows, 1):
        parts.append(
            f'<tr><td><a href="#r{i}">{i:02d} · {esc(r["run"])}</a>'
            f"{'　额外干预' if r['intervention'] else ''}</td><td>{r['stage']}</td>"
            f'<td class="{r["status"]}">{title(r)}</td><td>{len(r["decisions"])}</td>'
            f"<td>{r['api_calls']}</td><td>{r['confirmed_count']}</td><td>{cost(r['cost_micro_cny'])}</td>"
            f"<td>{r['frame_count']}</td></tr>"
        )
    parts.append(
        f"</tbody></table></div><p>共核对 {totals['frame_count']} 帧，记录 {totals['api_calls']} 次调用，"
        f"已知估算费用 {cost(totals['cost_micro_cny'])}。录像只计算 SHA-256，未解码。"
        "“行动结束”表示检测到结算页。评级图标各需至少 700 个青色像素。末帧三枚全亮可确认三星，"
        "一星或二星要求连续两帧一致，动画未点亮时保留未知。</p>"
    )
    for i, (r, f) in enumerate(zip(rows, folders, strict=True), 1):
        parts.append(section(i, r, f, out))
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    (out / "index.html").write_text("".join(parts) + SCRIPT, encoding="utf-8")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = build(args.folders, args.out)
    for row in report["trials"]:
        print(
            row["run"],
            row["stage"],
            title(row),
            row["confirmed_count"],
            row["api_calls"],
            cost(row["cost_micro_cny"]),
        )
    print(args.out / "index.html")


if __name__ == "__main__":
    main()
