"""根据只读统计和已核对的本地素材生成一份离线复盘页。"""

import argparse
import base64
import hashlib
import json
import math
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import quote

from ark import adb_study, study
from ark.pilot import NAMES

FRAME = re.compile(
    r"\d{3,}-(?:battle|view|pre-drop|selector|no-placement|feedback|settlement|failure)\.png"
)
SLOT = re.compile(r"(?:base-[ABCD]|transfer-[CD]|E[12]-[PE][01]|F[12]-[01]{2}|test-[EF][123])")
STOP = {
    "input_stop": "已停止输入",
    "abort": "运行中止",
    "guard_stop": "保护机制停止输入",
    "timeout": "观察超时",
    "manual": "人工接管",
    "takeover": "人工接管",
    "intervention": "人工干预",
    "rejected": "提案被拒绝",
}
STATUS = {"win", "loss", "manual", "interrupted", "invalid", "incomplete", "missing"}
PHASES = {"train", "base", "test", "transfer"}
FACING = {"up": "上", "down": "下", "left": "左", "right": "右"}
NUMERIC = """
planned started wins completed first_deploy_ok interrupted manual stars_known three_star_wins
mean_stars decisions mean_decisions mean_calls mean_confirmed mean_actions actions confirmed
calls duration_mean_ms duration_ms cost_micro_cny unknown_usage batch_p50_ms batch_p95_ms
request_p50_ms request_p95_ms stars invalid win_rate
""".split()


def _num(v):
    return v if type(v) in (float, int) and math.isfinite(v) else None


def _metrics(data):
    return {k: _num(data[k]) for k in NUMERIC if k in data}


def _label(value, pattern):
    return value if isinstance(value, str) and re.fullmatch(pattern, value) else None


def _identity(row):
    return dict(
        stage=_label(row.get("stage"), r"\d{1,2}-\d{1,2}"),
        group=_label(row.get("group"), "[A-F]"),
        phase=row.get("phase") if row.get("phase") in PHASES else None,
        generation=_num(row.get("generation")),
    )


def _asset(folder, name, expected):
    if not _label(expected, "[a-f0-9]{64}"):
        return None
    path = folder / name
    if not path.is_file() or path.resolve() != path:
        return None
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            return None
    return path


def _url(path, out):
    relative = Path(os.path.relpath(path, out)).as_posix()
    return quote(relative, safe="/._-")


def _videos(folder, out, row):
    path = folder / "video.json"
    if not path.is_file() or path.resolve() != path:
        return []
    try:
        doc = adb_study._manifest(folder, row)
        if doc["mode"] != "ark-adb":
            return []
        result = []
        for clip in doc["clips"]:
            file = _asset(folder, clip["filename"], clip["sha256"])
            if file is None:
                return []
            result.append(_url(file, out))
        return result
    except (OSError, IndexError, KeyError, TypeError, ValueError):
        return []


def _post_hoc(out, folder, row):
    """仅在第九局事件已复核且原片摘要匹配时，附加三张裁剪。绝不覆盖程序统计。"""
    manifest = out / "review9" / "post-hoc.json"
    source = folder / "recording.json"
    try:
        if not (
            row["slot"] == "E1-E1"
            and row["status"] == row["outcome"] == "interrupted"
            and row["autonomous_win"] is False
            and row["manual"] is False
            and manifest.is_file()
            and manifest.resolve() == manifest
            and source.is_file()
            and source.resolve() == source
        ):
            return None
        doc = study._read(manifest)
        if not (
            doc["slot"] == row["slot"]
            and doc["primary"] == row["status"]
            and doc["post_hoc"] == "video_only"
            and doc["regular_log_unchanged"] is True
            and doc["crop_xywh"] == [0, 46, 400, 346]
            and doc["events_sha256"] == row["events_sha256"]
            and doc["source_sha256"] == row["source_sha256"] == study._read(source)["source_sha256"]
            and _label(doc["source_sha256"], "[a-f0-9]{64}")
        ):
            return None
        first, middle, last = doc["frames"]
        samples = (first, middle, last)
        indices = [f["frame_index"] for f in samples]
        times = [f["pts_seconds"] for f in samples]
        count = doc["three_star_consecutive_frames"]
        if not (
            all(type(i) is int for i in indices)
            and 0 <= indices[0] < indices[1] < indices[2]
            and type(count) is int
            and count == indices[2] - indices[0] + 1
            and all(_num(t) is not None for t in times)
            and 0 <= times[0] < times[1] < times[2]
            and doc["interval_seconds"] == [times[0], times[2]]
        ):
            return None
        frames = []
        for frame in samples:
            name = f"settlement-{frame['frame_index']:05d}.png"
            if frame["image"] != name:
                return None
            path = _asset(manifest.parent, name, frame["sha256"])
            if not path or adb_study.star_pixels(path)["visible"] != 3:
                return None
            frames.append(dict(image=_url(path, out), at=frame["pts_seconds"]))
        return dict(count=count, frames=frames)
    except (OSError, IndexError, KeyError, TypeError, ValueError, OverflowError):
        return None


def _hud(fields):
    return {k: _num(fields.get(k)) for k in ("life", "cost", "slots", "kills", "total")}


def _tile(tile):
    if (
        isinstance(tile, list)
        and len(tile) == 2
        and all(type(i) is int and 0 <= i < 20 for i in tile)
    ):
        return tile
    return None


def _proposals(roles):
    """保留可核对的结构化选择，禁止直接转录模型理由或其他自由文本。"""
    result = []
    for key, label in (
        ("opening", "开局计划"),
        ("single", "单角色候选"),
        ("spatial", "空间候选"),
        ("resource", "资源优先级"),
    ):
        if key not in roles:
            continue
        answer = roles[key].get("answer")
        if not isinstance(answer, dict):
            continue
        if key == "resource":
            names = [n for n in (answer.get("priority") or []) if n in NAMES]
            entries = [" → ".join(names)] if names else []
            if _num(answer.get("reserve")) is not None:
                entries.append(f"保留 {answer['reserve']} 费")
            if answer.get("wait") is True:
                entries.append("建议等待")
        else:
            entries = []
            for candidate in answer.get("candidates") or []:
                if not isinstance(candidate, dict):
                    continue
                tile, name = _tile(candidate.get("tile")), candidate.get("operator")
                direction = candidate.get("direction")
                if tile and name in NAMES and isinstance(direction, str) and direction in FACING:
                    entries.append(f"{name} ({tile[0]}, {tile[1]}) 朝{FACING[direction]}")
        if entries:
            result.append([label, "　".join(entries[:12])])
    return result


def _timeline(folder, out, events):
    """只导出展示必需的字段。日志中的请求正文、错误消息、用户标识不进入页面。"""
    steps = []
    images = {}
    unavailable = 0
    start = next(
        (
            e["t_ms"]
            for e in events
            if e.get("reason") == "one_practice" and e["event"] == "dispatch"
        ),
        0,
    )
    latest = None
    current = None

    def add(title, event):
        item = dict(label=title, at=round((event["t_ms"] - start) / 1000, 1), parts=[])
        steps.append(item)
        return item

    def picture(item, title, name, hud=None):
        nonlocal unavailable
        url = None
        if isinstance(name, str) and FRAME.fullmatch(name):
            path = _asset(folder, name, images.get(name))
            if path:
                with path.open("rb") as stream:
                    header = stream.read(24)
                size = tuple(int.from_bytes(header[i : i + 4], "big") for i in (16, 20))
                expected = (400, 346) if name.endswith("-settlement.png") else (1280, 720)
                if header.startswith(b"\x89PNG\r\n\x1a\n") and size == expected:
                    url = _url(path, out)
        if url is None:
            unavailable += 1
        item["parts"].append(dict(title=title, image=url, hud=_hud(hud or {})))

    for event in events:
        kind = event["event"]
        if kind == "frame":
            latest = event["image"]
            images[latest] = event["sha256"]
        elif kind == "battle":
            picture(add("开局", event), "战场", latest, event["hud"])
        elif kind == "observation":
            current = add("观察", event)
            current["available"] = [
                f"{c['name']} {c['cost']} 费"
                for c in event.get("state", {}).get("cards", [])
                if isinstance(c, dict)
                and c.get("available") is True
                and c.get("name") in NAMES
                and _num(c.get("cost")) is not None
            ][:12]
            picture(current, "决策帧", event["image"], event["hud"])
        elif kind == "decision" and current:
            action, trace = event["action"], event["trace"]
            name = action.get("operator")
            tile = action.get("tile", [])
            current.update(
                calls=_num(trace.get("calls")),
                elapsed=_num(trace.get("elapsed_ms")),
                label=(
                    "等待" if action.get("type") == "wait" else name if name in NAMES else "部署"
                ),
                tile=_tile(tile),
                direction=FACING.get(action.get("direction")),
                proposals=_proposals(trace.get("roles") or {}),
                result="等待" if action.get("type") == "wait" else "无确认回执",
            )
        elif kind == "authorized" and current:
            picture(current, "部署前复核", event["image"], event.get("hud"))
        elif kind == "geometry" and current:
            current["offset"] = _num(event.get("offset_px"))
            picture(current, "选向框", latest)
        elif kind == "receipt" and current:
            receipt = dict(
                result="已确认" if event.get("ok") is True else "未确认",
                located=event.get("located") is True,
                absent=event.get("absent") is True,
                beforeSlots=_num(event.get("before", {}).get("slots")),
                afterSlots=_num(event.get("after", {}).get("slots")),
            )
            current.update(receipt)
            count = sum("receipt" in p for p in current["parts"])
            picture(current, "回执 " + str(count + 1), event["image"], event.get("after"))
            current["parts"][-1]["receipt"] = receipt
        elif kind in ("stale", "no_placement") and current:
            if kind == "no_placement":
                current["result"] = "未放置"
                picture(current, "未放置", latest)
            elif current.get("result") != "未放置":
                current["result"] = "提案失效"
                if latest and latest.endswith("-pre-drop.png"):
                    picture(current, "部署前复核", latest)
        elif kind in STOP:
            current = add(STOP[kind], event)
            current["result"] = "停止"
            if event.get("reason") == "无法核实落点，停止操作":
                current["result"] = "落点未核实，已停止输入"
            if (trace := event.get("trace")) and trace.get("calls"):
                current.update(
                    calls=_num(trace["calls"]),
                    elapsed=_num(trace.get("elapsed_ms")),
                    result="模型超时" if trace.get("error") == "timeout" else "模型请求未完成",
                )
            if latest and latest.endswith(
                ("-view.png", "-pre-drop.png", "-feedback.png", "-selector.png")
            ):
                picture(current, "停止前", latest)
        elif kind in ("settlement", "failed"):
            title = "结算" if kind == "settlement" else "行动失败"
            picture(add(title, event), title, latest)
    return steps, unavailable


def _episode(row, folder, out):
    status = row.get("status")
    item = dict(
        **_identity(row),
        slot=row["slot"],
        status=status if status in STATUS else "missing",
        steps=[],
        videos=[],
        unavailable=0,
    )
    if not row.get("started") or status not in {"manual", "interrupted", "win", "loss"}:
        return item
    item.update(_metrics(row))
    for role in ("p_id", "e_id"):
        item[role] = _label(row.get(role), "[PE][1-3](?:-[EF])?")
    try:
        path = _asset(folder, "events.jsonl", row.get("events_sha256"))
        if not path:
            raise ValueError
        events = study._timeline(path)
        if events[0].get("slot") != row["slot"] or events[0].get("group_trial") is not True:
            raise ValueError
        item["steps"], item["unavailable"] = _timeline(folder, out, events)
        item["videos"] = _videos(folder, out, row)
        if (folder / "video.json").exists():
            warning = json.loads((folder / "video.json").read_text(encoding="utf8")).get("recovery")
            if warning:
                item["recovery"] = warning["description"]
    except (OSError, TypeError, AttributeError, KeyError, ValueError, IndexError):
        item["sourceError"] = True
    return item


def _primary(raw):
    pending = dict(ready=False)
    if not isinstance(raw, dict) or raw.get("ready") is not True:
        return pending
    try:
        groups = {}
        for name in ("E", "F"):
            group = raw["groups"][name]
            ci = group["wilson95"]
            if len(ci) != 2 or not all(_num(n) is not None and 0 <= n <= 1 for n in ci):
                return pending
            if (
                group["started"] != 3
                or _num(group["win_rate"]) is None
                or not ci[0] <= group["win_rate"] <= ci[1]
                or group["wins"] not in range(4)
                or group["win_rate"] != group["wins"] / group["started"]
            ):
                return pending
            groups[name] = dict(
                **_metrics(group),
                ci=ci,
                p=_label(group["p_hash"], "[a-f0-9]{64}"),
                e=_label(group["e_hash"], "[a-f0-9]{64}"),
            )
            if not groups[name]["p"] or not groups[name]["e"]:
                return pending
        same = all(groups["E"][k] == groups["F"][k] for k in ("p", "e"))
        if _num(raw["delta_pp"]) is None or _num(raw["fisher_two_sided_p"]) is None:
            return pending
        return dict(
            ready=True,
            groups=groups,
            same=same,
            delta=_num(raw["delta_pp"]),
            fisher=_num(raw["fisher_two_sided_p"]),
            stage=_label(raw.get("stage"), r"\d+-\d+"),
        )
    except (KeyError, TypeError, AttributeError):
        return pending


def payload(root, out):
    root, out = Path(root).resolve(), Path(out).resolve()
    report = study._read(out / "report.json")
    plan = study._unlock(root / "study.json")
    if plan.get("backend") != "adb" or study._digest(study._json(plan)) != report.get(
        "plan_sha256"
    ):
        raise ValueError("统计和正式实验计划摘要不符")
    rows = {r["slot"]: r for r in report.get("episodes", []) if isinstance(r, dict) and "slot" in r}
    items = []
    for number, (slot, spec) in enumerate(plan["slots"].items(), 1):
        folder = root / "runs" / slot
        if not SLOT.fullmatch(slot) or folder.resolve() != folder:
            raise ValueError("局号或目录不符合登记要求")
        row = rows.get(slot, dict(spec, slot=slot, status="missing"))
        if _identity(row) != _identity(spec):
            raise ValueError("统计与局票分组不一致")
        item = _episode(row, folder, out)
        if number == 9 and item["steps"] and not item.get("sourceError"):
            if supplement := _post_hoc(out, folder, row):
                item["supplement"] = supplement
        items.append(item)
    return dict(
        items=items,
        totals=_metrics(report.get("totals") or {}),
        primary=_primary(report.get("primary")),
        groups=[
            _identity(g) | _metrics(g) for g in report.get("groups", []) if isinstance(g, dict)
        ],
    )


PAGE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none'; form-action 'none'; img-src 'self' file:; media-src 'self' file:; style-src 'unsafe-inline'; script-src 'sha256-__HASH__'">
<title>明日方舟 · 正式演习复盘</title>
<style>
*{box-sizing:border-box}
:root{color-scheme:dark;--bg:#0d131c;--panel:#151f2c;--line:#2a3747;--muted:#9cacc0;--text:#edf4fc;--mint:#62e5c6;--blue:#8fb7ff;--warm:#ffcb80;--rose:#ff999d}
html{scroll-padding-top:18px}
body{margin:0;background:linear-gradient(140deg,#122130 0,transparent 42rem),var(--bg);color:var(--text);font:14px/1.55 "Microsoft YaHei","PingFang SC",system-ui,sans-serif;font-variant-numeric:tabular-nums}
button,input,select{font:inherit;color:inherit;border:1px solid var(--line);border-radius:7px;background:#101925}
button,select{cursor:pointer}button{padding:6px 11px}
button:hover,select:hover,a:hover{border-color:var(--mint);color:var(--mint)}
:focus-visible{outline:2px solid var(--mint);outline-offset:3px}
button[aria-pressed=true]{color:var(--mint);background:#193938;border-color:#317466}
button:disabled{cursor:default;opacity:.45;color:var(--muted);border-color:var(--line)}
a{color:var(--blue);text-decoration:none}
h1,h2,h3,p{margin:0}h1{font-size:clamp(25px,3vw,36px);line-height:1.2;letter-spacing:.03em}
h2{font-size:20px}h3{font-size:16px}
small,.muted{color:var(--muted);font-size:13px}
.wrap{width:min(1340px,95%);margin:auto}
.top,.row,.pager,.title,.brand,nav,.buttons,.navlinks{display:flex;align-items:center;gap:12px}
.row,.title,.top{justify-content:space-between}
.top{padding:20px 0;border-bottom:1px solid var(--line)}
.brand{font-size:15px;font-weight:700;letter-spacing:.035em}
.brand svg{width:30px;height:30px;color:var(--mint)}
nav a{color:var(--muted);padding:6px 4px}
.title{margin:28px 0 24px;gap:24px}
.title p{margin-top:8px}.metrics{display:flex;gap:clamp(16px,3vw,44px);flex-wrap:wrap}
.metric{display:grid;gap:4px}
.metric strong{font-size:23px;color:var(--text);font-weight:600;line-height:1.2}
.metric:first-child strong{color:var(--mint)}
.layout{display:grid;grid-template-columns:clamp(260px,23vw,318px) minmax(0,1fr);gap:16px;align-items:stretch}
.panel{min-width:0;border:1px solid var(--line);background:var(--panel);border-radius:14px}
.roster{display:flex;flex-direction:column;min-height:0}
.railhead{padding:16px 14px 12px;border-bottom:1px solid var(--line)}
.filters{display:grid;grid-template-columns:1fr 1fr;gap:7px;margin-top:13px}
.filters>*{width:100%;padding:8px 7px;font-size:13px;min-width:0}
.link{background:none;padding:2px;color:var(--mint);border:none;font-size:13px}
.rail{flex:1;min-height:0;position:relative}
#list{position:absolute;inset:0;overflow:auto;padding:10px;scrollbar-width:thin}
.entry{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:center;gap:4px 9px;width:100%;background:none;text-align:left;margin-bottom:4px;padding:12px;border:1px solid transparent;border-radius:9px}
.entry:hover{background:#1d2d3e;border-color:#334b64}
.entry b,.mono,.time{font:600 14px/1.4 ui-monospace,Consolas,monospace;letter-spacing:.02em}
.entry small{grid-column:1/-1}.badge{font-size:12px;font-weight:600;border-radius:5px;padding:3px 7px;color:var(--muted);background:#253345}
.win{color:var(--mint);background:#153e39}.loss,.invalid{color:var(--rose);background:#432830}
.manual,.interrupted,.incomplete{color:var(--warm);background:#473722}
.review{padding:17px 19px;min-height:590px}
.review .row{flex-wrap:wrap;gap:10px}.review .row+.row{margin-top:11px}
.rowstart{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.buttons{gap:5px;flex-wrap:wrap}.buttons button{font-size:13px}
.info{display:flex;gap:8px 18px;color:var(--muted);flex-wrap:wrap;margin:7px 0 13px;font-size:13px}
.info b{color:var(--text);font-weight:500}
.screen{display:grid;place-items:center;position:relative;border-radius:9px;background:#090e14;overflow:hidden;aspect-ratio:16/9}
.screen img,.screen video,.screen a{display:block;width:100%;height:100%;object-fit:contain;min-height:0;max-height:100%}
.screen a,.screen video{position:absolute;inset:0}
.screen .empty,.empty{padding:28px 18px;text-align:center;color:var(--muted)}
.strip{display:flex;gap:7px;overflow-x:auto;scrollbar-width:thin;padding:4px 1px 9px;margin-top:11px}
.step{display:grid;gap:2px;text-align:left;white-space:nowrap;padding:8px 14px;position:relative;flex:none}
.time{font-size:11px;color:var(--muted)}
.strip .step[aria-pressed=true] .time{color:var(--mint)}
.sub{display:flex;justify-content:space-between;gap:10px;align-items:center;flex-wrap:wrap;padding:2px 0}
.facts{display:flex;gap:6px 15px;flex-wrap:wrap;font-size:13px;color:var(--muted);line-height:1.75;margin-top:8px}
.facts strong{color:var(--mint);font-weight:600}.facts strong.warn,.warn{color:var(--warm)}
.proposal{font-size:13px;background:#101925;border-radius:8px;padding:10px 14px;margin-top:11px}
.proposal summary{cursor:pointer;color:var(--blue)}
.proposal p{margin-top:7px;line-height:1.8}.proposal b{display:inline-block;min-width:95px;color:var(--muted)}
.notice{padding:14px 17px;background:#112833;color:#b6d5e1;border-radius:8px;line-height:1.8}
.supplement{display:flex;align-items:center;gap:12px 18px;flex-wrap:wrap;background:#28261f;border:1px solid #58482e;border-radius:10px;padding:12px 15px;margin:0 0 14px}
.supplement>div:first-child{flex:1 1 230px}
.supplement h3{font-size:14px;color:var(--warm);margin-bottom:3px}
.supplement p{font-size:13px;color:#e3dacb}
.thumbs{display:flex;align-items:start;gap:8px}
.thumbs a{font:12px/1.4 ui-monospace,Consolas,monospace;text-align:center;color:var(--warm)}
.thumbs img{width:clamp(56px,18vw,82px);aspect-ratio:400/346;display:block;object-fit:contain;border-radius:5px;margin:0 auto 3px}
.thumbs a:hover img{outline:1px solid var(--warm)}
.section{margin-top:26px;padding:23px 25px}
.section h2{margin-bottom:6px}
.kicker{font:600 12px/1.5 ui-monospace,Consolas,monospace;color:var(--mint);letter-spacing:.11em;text-transform:uppercase}
.comparison{display:grid;grid-template-columns:minmax(0,1fr) 240px;gap:28px;margin:20px 0}
.estimate{background:#101925;padding:20px;border-radius:10px;display:grid;align-content:center;gap:4px}
.estimate b{font-size:32px;line-height:1.3;color:var(--mint)}
.interval{margin:6px 0 18px}.interval span{color:var(--muted);font-size:13px}
.track{height:16px;position:relative;background:#0b121c;border-radius:5px;margin:10px 7px}
.band{position:absolute;height:6px;top:5px;border-radius:4px;opacity:.65}
.point{position:absolute;transform:translateX(-50%);width:14px;height:14px;top:1px;border-radius:50%;box-shadow:0 0 0 2px #111b29}
.scroll{overflow-x:auto;margin:16px 0 12px}
table{width:100%;border-collapse:collapse;white-space:nowrap;font-size:13px}
th,td{text-align:right;padding:12px;border-bottom:1px solid var(--line)}
th{font-weight:500;color:var(--muted);font-size:12px;background:#101925}
th:first-child,td:first-child{text-align:left;position:sticky;left:0;background:#152130}
tbody tr:hover{background:#1d2e41}
.spark{display:inline-block;width:58px;background:var(--line);height:6px;border-radius:3px;margin-right:10px;vertical-align:middle;overflow:hidden}
.spark i{display:block;background:var(--mint);height:100%}
footer{margin:24px auto 35px!important;display:flex;justify-content:space-between;gap:15px;flex-wrap:wrap}
[hidden]{display:none!important}
@media(max-width:970px){
.title{display:grid;gap:18px}.metrics{justify-content:space-between}
.layout{grid-template-columns:240px minmax(0,1fr)}.review{padding:14px;min-height:510px}
.comparison{grid-template-columns:1fr}.estimate{grid-template-columns:auto 1fr;align-items:center;gap:7px 18px}
}
@media(max-width:760px){
.wrap{width:94%}.top{flex-wrap:wrap;gap:8px;padding:13px 0}.top nav{gap:13px}
.title{margin:18px 0}.title p{font-size:12px}.metrics{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.metric strong{font-size:20px}.metric{gap:3px}
.layout{display:flex;flex-direction:column;gap:12px}.review{min-height:0;padding:13px}
.filters{margin-top:10px}.railhead{padding:12px}.rail{flex:none}
#list{position:static;display:flex;gap:5px;padding:8px;overflow-x:auto}
.entry{width:176px;flex:none;padding:9px;margin:0}
.entry small{font-size:12px}.section{padding:16px}
.comparison{gap:10px}.estimate{display:block}.estimate b{display:block}
.interval .row{flex-wrap:wrap;gap:4px}.section h2{font-size:18px}
.buttons button{padding:5px 8px;font-size:12px}.info{gap:4px 13px;font-size:12px}
.strip .step{padding:6px 10px}footer{font-size:12px}
}
</style></head>
<body><div class="wrap">
<header class="top">
<div class="brand"><svg viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M15 2 2 15l13 13 13-13z M9 15l6-6 6 6-6 6z M22 29l7-7"/></svg>明日方舟 <span class="muted">多模态 GUI 智能体</span></div>
<nav><a href="#review">逐局复盘</a><a href="#compare">留出比较</a><a href="#groups">分组统计</a></nav>
</header>
<main>
<div class="title"><div><h1>正式演习复盘</h1><p class="muted">本地证据 · 720P 视角 · 按实验阶段排列</p></div>
<div class="metrics" id="summary"></div></div>
<div id="annotations"></div>
<div class="layout" id="review">
<aside class="panel roster">
<div class="railhead"><div class="row"><h3>演习列表 <small id="count"></small></h3><button class="link" id="reset">重置筛选</button></div>
<div class="filters">
<select aria-label="实验阶段" id="phase"></select><select aria-label="实验组别" id="group"></select>
<select aria-label="对局结果" id="result"></select><input aria-label="搜索局号或关卡" type="search" id="query" placeholder="局号或关卡">
</div></div>
<div class="rail"><div id="list" role="group" aria-label="登记的实验局"></div></div>
</aside>
<article class="panel review" id="detail" aria-live="polite"></article>
</div>
<section class="panel section" id="compare"><div class="kicker">01 / E × F</div><h2>冻结策略的留出比较</h2><div id="primary"></div></section>
<section class="panel section" id="groups">
<div class="kicker">02 / A – F</div><h2>分阶段统计</h2>
<p class="muted">点击阶段与组名查看对应局次。表格按全部登记局汇总，不随上方筛选改变。</p>
<div class="scroll" id="table"></div>
<p class="muted">自主胜率以已启动局为分母，接管和中断计入分母。每局模型决策数只计成功返回的模型批次，复用计划不增加决策数。延迟为模型批次实测中位数，费用仅含局内已知回执估价。</p>
</section>
</main>
<footer><small>离线快照 · 画面与视频保留在原实验目录 · 仅供本地复核</small>
<div class="navlinks"><a href="episodes.csv">逐局 CSV</a><a href="groups.csv">分组 CSV</a><a href="report.md">统计说明</a></div></footer>
</div>
<noscript>请启用本地 JavaScript 查看复盘。</noscript>
<script type="application/json" id="data">__DATA__</script>
<script>__SCRIPT__</script></body></html>"""

SCRIPT = r"""
'use strict';
const $ = id => document.getElementById(id);
const data = JSON.parse($('data').textContent);
const known = Number.isFinite;
const fmt = (n,d=0) => known(n) ? n.toFixed(d) : '—';
const ratio = (a,b) => fmt(a)+' / '+fmt(b);
const secs = n => known(n) ? fmt(n/1000,2)+' s' : '—';
const pct = n => known(n) ? fmt(n*100,1)+'%' : '—';
const cost = n => known(n) ? '¥'+fmt(n/1e6,6) : '—';
const phase = r => r.phase==='train' ? 'train'+r.generation : r.phase;
const phases = {base:'基础', transfer:'迁移', train1:'训练 · 第 1 代',train2:'训练 · 第 2 代', test:'冻结测试'};
const design = {A:'开局一次规划',B:'单角色逐步决策',C:'双角色无技能',D:'双角色初版技能',E:'独立优化',F:'协同进化'};
const results = {win:'自主胜利',loss:'失败',interrupted:'中断',manual:'人工接管',invalid:'证据异常',incomplete:'未完成',missing:'缺少结果'};
const label = r => (phases[phase(r)]||'—')+' · '+(r.group||'—')+' 组';
const priority = ['base','transfer','train1','train2','test'];
for(const key of ['items','groups']){
  data[key].sort((a,b)=>priority.indexOf(phase(a))-priority.indexOf(phase(b)) ||
    (a.group||'').localeCompare(b.group||''));
}
function el(parent, tag, text, cls){
  const node = document.createElement(tag);
  if(text!=null) node.textContent=text;
  if(cls) node.className=cls;
  if(parent) parent.append(node);
  return node;
}
const box=(parent,cls) => el(parent,'div',null,cls);
const hint=(parent,text) => el(parent,'p',text,'muted');
function button(parent,text,onclick,active,cls){
  const b=el(parent,'button',text,cls);
  b.type='button';
  if(active!=null)b.setAttribute('aria-pressed',String(active));
  b.onclick=onclick;
  return b;
}
function badge(parent,r){
  const text=r.status==='win' && known(r.stars) ? fmt(r.stars)+' 星胜利' : results[r.status];
  el(parent,'span',text,'badge '+r.status);
}
function reveal(parent,child){
  if(!child)return;
  const a=parent.getBoundingClientRect(), b=child.getBoundingClientRect();
  parent.scrollLeft+=Math.min(0,b.left-a.left)+Math.max(0,b.right-a.right);
  parent.scrollTop+=Math.min(0,b.top-a.top)+Math.max(0,b.bottom-a.bottom);
}
function metric(title,value){
  const node=box($('summary'),'metric');
  el(node,'small',title);
  el(node,'strong',value);
}
const t=data.totals;
metric('复核启动 / 登记',ratio(t.started,data.items.length));
metric('确认部署 / 尝试',ratio(t.confirmed,t.actions));
metric('模型请求',fmt(t.calls));
metric('批次延迟中位数',secs(t.batch_p50_ms));

function showFrame(parent,part){
  if(!part || !part.image){
    el(parent,'p','该节点没有可核验的截图','empty');
    return;
  }
  const link=el(parent,'a');
  link.href=part.image;
  link.target='_blank';
  link.rel='noopener noreferrer';
  link.title='打开原尺寸截图';
  const photo=el(link,'img');
  photo.alt=part.title;
  photo.onerror=()=>{
    parent.replaceChildren();
    el(parent,'p','截图无法打开，请检查相对路径。','empty');
  };
  photo.src=part.image;
}
function facts(parent,s,p){
  if(p&&p.receipt)s={...s,...p.receipt};
  const line=box(parent,'facts');
  if(s.result) el(line,'strong',s.result,['已确认','等待'].includes(s.result)?'':'warn');
  const add=text=>el(line,'span',text);
  if(s.tile)add('提案 ('+s.tile.join(', ')+')'+(s.direction?' · 朝'+s.direction:''));
  if(s.calls===0)add('复用开局计划');
  if(s.calls>0)add(fmt(s.calls)+' 次请求'+(known(s.elapsed)?' · '+secs(s.elapsed):''));
  if(known(s.offset))add('选框偏移 '+fmt(s.offset,1)+' px');
  if(known(s.beforeSlots)&&known(s.afterSlots))add('余位 '+fmt(s.beforeSlots)+' → '+fmt(s.afterSlots));
  if(s.located!=null)add(s.located?'目标格有落地证据':'目标格未确认');
  if(s.absent!=null)add(s.absent?'卡牌已离栏':'离栏未确认');
  if(!p)return;
  const h=p.hud;
  const hud=[];
  if(known(h.life))hud.push('生命 '+fmt(h.life));
  if(known(h.cost))hud.push('费用 '+fmt(h.cost));
  if(known(h.slots))hud.push('可部署 '+fmt(h.slots));
  if(known(h.kills))hud.push('击杀 '+ratio(h.kills,h.total));
  if(hud.length)hint(parent,p.title+'　'+hud.join('　'));
}
function supplement(parent,r,overview){
  const note=r.supplement;
  if(!note)return;
  const block=box(parent,'supplement'), text=box(block);
  el(text,'h3','第 9 局 · '+r.slot+'　程序记录中断，录像复核可见三星');
  const frames=note.frames;
  const times=String(frames[0].at)+'–'+String(frames[2].at)+' 秒';
  el(text,'p','事后复核记录显示，原片 '+times+' 连续 '+fmt(note.count)+' 帧出现三星。程序未记录结算，统计仍计为中断。');
  if(!overview)el(text,'p','据参与者说明，结算后发生误触。点击查看首、中、末三张结算裁剪，时间取自原片。');
  const thumbs=box(block,'thumbs');
  for(const frame of overview?[frames[1]]:frames){
    const link=el(thumbs,'a');
    link.href=frame.image;
    link.target='_blank';
    link.rel='noopener noreferrer';
    const img=el(link,'img');
    img.alt='第 9 局结算裁剪 · '+frame.at+' 秒';
    img.src=frame.image;
    if(!overview)el(link,'span',fmt(frame.at,3)+' s');
  }
  if(overview)button(block,'查看第 9 局',()=>{
    $('phase').value=$('group').value=$('result').value='';
    $('query').value=r.slot;
    refresh();
    $('review').scrollIntoView();
  });
}
function inspect(r){
  const panel=$('detail');
  panel.replaceChildren();
  if(!r){
    el(panel,'p','没有符合筛选条件的对局，请尝试重置筛选。','empty');
    return;
  }
  const header=box(panel,'row'), title=box(header,'rowstart'), modes=box(header,'buttons');
  el(title,'h2',r.slot+' · '+r.stage);
  badge(title,r);
  const meta=box(panel,'info');
  el(meta,'span',label(r)+' · '+(design[r.group]||''));
  function field(k,v){el(el(meta,'span',k+' '),'b',v);}
  if(known(r.decisions)){
    field('模型决策',fmt(r.decisions));
    field('确认 / 尝试',ratio(r.confirmed,r.actions));
    field('用时',secs(r.duration_ms));
    field('已知估价',cost(r.cost_micro_cny));
    if(r.unknown_usage)field('用量未知',fmt(r.unknown_usage)+' 次');
    if(r.p_id || r.e_id)field('策略',[r.p_id,r.e_id].filter(Boolean).join(' + '));
  }
  if(r.sourceError || (!r.steps.length&&!r.videos.length)){
    el(panel,'p',r.sourceError?'日志缺失或摘要不符，已停止展示该局素材。':'本局尚无通过复核的逐帧记录。','notice');
    return;
  }
  supplement(panel,r,false);
  const body=box(panel);
  let step=Math.max(0,r.steps.findIndex(s=>s.calls>0)),part=0,clip=-1;
  function render(){
    modes.replaceChildren();
    body.replaceChildren();
    button(modes,'决策与回执',()=>{clip=-1;render();},clip<0).disabled=!r.steps.length;
    if(!r.videos.length)button(modes,'录像不可用',null,false).disabled=true;
    r.videos.forEach((url,i)=>button(modes,i?'续录':'脱敏录像',()=>{clip=i;render();},clip===i));
    const screen=box(body,'screen');
    if(clip>=0){
      const video=el(screen,'video');
      video.controls=true;
      video.playsInline=true;
      video.preload='metadata';
      video.onerror=()=>{
        screen.replaceChildren();
        el(screen,'p','录像无法播放，请确认文件路径和本地解码支持。','empty');
      };
      video.src=r.videos[clip];
      const foot=box(body,'info');
        el(foot,'span',r.recovery||'已移除音轨及源文件元数据。结算页只保留核验区域。');
      const a=el(foot,'a','单独打开录像');
      a.href=r.videos[clip];a.target='_blank';a.rel='noopener noreferrer';
      return;
    }
    const selected=r.steps[step];
    if(!selected)return;
    showFrame(screen,selected.parts[part]);
    const strip=box(body,'strip');
    let focus;
    r.steps.forEach((s,i)=>{
      const btn=button(strip,null,()=>{step=i;part=0;render();},step===i,'step');
      if(step===i)focus=btn;
      el(btn,'span',(s.at>=0?'+':'')+fmt(s.at,1)+' s','time');
      el(btn,'span',s.label,s.result==='停止'?'warn':'');
    });
    const sub=box(body,'sub'), tabs=box(sub,'buttons');
    selected.parts.forEach((p,i)=>button(tabs,p.title,()=>{part=i;render();},i===part));
    el(sub,'small','事件 '+ratio(step+1,r.steps.length));
    facts(body,selected,selected.parts[part]);
    if(selected.direction)hint(body,'朝向来自动作提案，视觉回执仅核对部署。');
    const rows=[...(selected.proposals||[])];
    if(selected.available?.length)rows.unshift(['当帧可用',selected.available.join('　')]);
    if(rows.length){
      const more=el(body,'details',null,'proposal');
      el(more,'summary','查看可用干员和决策候选');
      for(const [key,value] of rows){
        const line=el(more,'p');
        el(line,'b',key);el(line,'span',value);
      }
    }
    if(r.unavailable)el(body,'p',fmt(r.unavailable)+' 个截图引用未通过校验。','warn');
    reveal(strip,focus);
  }
  if(!r.steps.length)clip=0;
  render();
}
function options(id,all,dict){
  el($(id),'option',all).value='';
  for(const [k,v] of Object.entries(dict))el($(id),'option',v).value=k;
}
options('phase','全部阶段',phases);
options('group','全部组别',Object.fromEntries(Array.from('ABCDEF',k=>[k,k+' · '+design[k]])));
options('result','全部结果',results);
let current=data.items.find(r=>r.steps.length);
function refresh(){
  const items=data.items.filter(r=>{
    const q=$('query').value.trim().toLowerCase();
    return (!$('phase').value||phase(r)===$('phase').value) &&
      (!$('group').value||r.group===$('group').value) &&
      (!$('result').value||r.status===$('result').value) &&
      (r.slot+' '+r.stage).toLowerCase().includes(q);
  });
  $('count').textContent=ratio(items.length,data.items.length);
  if(!items.includes(current))current=items[0];
  const list=$('list');
  list.replaceChildren();
  let active;
  for(const r of items){
    const b=button(list,null,()=>{
      if(active)active.setAttribute('aria-pressed','false');
      active=b;
      current=r;
      b.setAttribute('aria-pressed','true');
      inspect(r);
      reveal(list,b);
    },r===current,'entry');
    if(r===current)active=b;
    el(b,'b',r.slot);
    badge(b,r);
    el(b,'small',r.stage+' · '+label(r));
  }
  inspect(current);
  reveal(list,active);
}
function filter(group){
  $('phase').value=group?phase(group):'';
  $('group').value=group?group.group:'';
  $('result').value=$('query').value='';
  refresh();
  if(group)$('review').scrollIntoView();
}
for(const id of ['phase','group','result'])$(id).onchange=refresh;
$('query').oninput=refresh;
$('reset').onclick=()=>filter();
for(const r of data.items)supplement($('annotations'),r,true);
refresh();

function comparison(p){
  const panel=$('primary');
  if(!p.ready){
    el(panel,'p','主比较待复核。每组需要两代训练完整，且三局冻结测试均通过复核。','notice');
    return;
  }
  hint(panel,(p.stage||'留出关卡')+' · 仅含两组冻结后的测试局。圆点表示自主胜率，横线表示各组 Wilson 95% 区间。');
  const grid=box(panel,'comparison'), graph=box(grid), estimate=box(grid,'estimate');
  for(const key of ['E','F']){
    const g=p.groups[key], color=key==='E'?'var(--blue)':'var(--mint)';
    const cell=box(graph,'interval'), top=box(cell,'row');
    el(top,'b',key+' 组　'+pct(g.win_rate)+'　'+ratio(g.wins,g.started)+' 局').style.color=color;
    el(top,'span',pct(g.ci[0])+' – '+pct(g.ci[1]));
    const track=box(cell,'track'), band=box(track,'band'), point=box(track,'point');
    band.style.background=point.style.background=color;
    band.style.left=pct(g.ci[0]);
    band.style.width=pct(g.ci[1]-g.ci[0]);
    point.style.left=pct(g.win_rate);
    const hash=el(cell,'small','空间 '+g.p.slice(0,12)+'　资源 '+g.e.slice(0,12));
    hash.title=g.p+' / '+g.e;
  }
  el(estimate,'small','F − E 胜率差（百分点）');
  el(estimate,'b',(p.delta>0?'+':'')+fmt(p.delta,2));
  el(estimate,'small','Fisher 双侧 p = '+fmt(p.fisher,4));
  const caution=p.same?'两组冻结策略的空间规则和资源规则哈希均相同，胜率差不可归因于策略或进化方法。':
    '两组冻结策略摘要不同。每组仅三局，无法据此断言某种进化方法更优。';
  el(panel,'p',caution+'同一设备与队伍在同一关卡的重复演习未必独立，区间和检验仅作描述。','notice');
}
function table(rows){
  const sheet=el($('table'),'table'),header=el(el(sheet,'thead'),'tr');
  for(const key of ['阶段与组别','关卡','启动 / 登记','自主胜率','胜局','中断','接管','胜局均星','每局决策','确认 / 尝试','每局用时','批次中位','已知估价']){
    el(header,'th',key).scope='col';
  }
  const body=el(sheet,'tbody');
  for(const r of rows){
    const tr=el(body,'tr');
    const cell=text=>el(tr,'td',text);
    button(cell(),label(r),()=>filter(r),null,'link');
    cell(r.stage||'—');
    cell(ratio(r.started,r.planned));
    const bar=cell();
    if(known(r.win_rate))el(el(bar,'span',null,'spark'),'i').style.width=pct(r.win_rate);
    el(bar,'span',pct(r.win_rate));
    for(const n of [r.wins,r.interrupted,r.manual]) cell(r.started?fmt(n):'—');
    cell(fmt(r.mean_stars,2));
    cell(fmt(r.mean_decisions,2));
    cell(r.started?ratio(r.confirmed,r.actions):'—');
    cell(secs(r.duration_mean_ms));
    cell(secs(r.batch_p50_ms));
    cell(r.started?cost(r.cost_micro_cny):'—');
  }
}
comparison(data.primary);
table(data.groups);
"""


def run(root, out):
    root, out = Path(root).resolve(), Path(out).resolve()
    if out.is_relative_to(root):
        raise ValueError("统计目录须位于正式实验目录之外")
    data = json.dumps(payload(root, out), ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    data = data.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    digest = base64.b64encode(hashlib.sha256(SCRIPT.encode("utf8")).digest()).decode("ascii")
    html = PAGE.replace("__HASH__", digest).replace("__SCRIPT__", SCRIPT).replace("__DATA__", data)
    destination = out / "index.html"
    with tempfile.NamedTemporaryFile(dir=out, delete=False) as file:
        temp = Path(file.name)
    try:
        temp.write_text(html, encoding="utf8", newline="\n")
        temp.replace(destination)
    finally:
        temp.unlink(missing_ok=True)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="登记的正式实验目录")
    parser.add_argument("stats", type=Path, help="ark.formal_stats 生成的独立目录")
    args = parser.parse_args()
    run(args.root, args.stats)
    print("已在统计目录生成离线复盘页 index.html")


if __name__ == "__main__":
    main()
