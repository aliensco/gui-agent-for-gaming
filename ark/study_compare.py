"""只读汇总两轮正式实验、固定脚本、独立攻略验证和工程复测。"""

import argparse
import csv
import json
import os
import re
from pathlib import Path
from urllib.parse import quote

from . import adb_study as adb
from . import study
from .round2_support import MEDIC, MELEE
from .round2_verify import PLANS, require
from .transfer_report import sha

COHORTS = {
    "formal28": ("第一轮", 28, PLANS["formal28"]),
    "round2c": ("第二轮", 28, PLANS["round2c"]),
    "fixed6": ("固定脚本", 6, "dc8467bb5daa6d36301ea9ecf86b00695319717ef6f4440e77835ba9501c5880"),
    "guide9": ("攻略增强", 9, "c0ca338daafe6570189de15fe099c76f2a6e1aee33369d8c2988ad372befef01"),
    "repair3": ("工程复测", 3, "db646a98a9d98c20e81c2b7ad16085060f280eccff964e439281e41e1c7180ef"),
    "edge3": ("选向复测", 3, "ac90329c8018d556e33f8c05cf7490d00acb00120e450a99d23486ad9bb9283d"),
    "lanes3": ("三路复测", 3, "f78d626ee246076ec411d13283e99722db74fc995f34ee5eebceba8fc71e077c"),
}
PHASES = {
    "base": "基础",
    "transfer": "迁移",
    "train": "训练",
    "test": "留出",
    "fixed": "脚本",
    "guide": "补充",
}
OUTCOMES = {"win": "胜利", "loss": "失败", "interrupted": "中断"}
PRIVATE_RESULT = "5d3b7c17d6d9fc0a9a8ffbd0e47fc51c71e06580a9af9b0cf2079bbcecbe35d6"
TAKEOVER = (
    "首轮第 9 局在结算双帧确认前发生接管，按中断计入分母，不计自主通关。公开录像末段已全黑遮挡。"
)
CSV = dict(
    cohort="轮次",
    index="轮内序号",
    slot="局号",
    stage="关卡",
    phase="阶段",
    group="实验组",
    generation="代次",
    policy="策略组合",
    status="结局",
    stars="星级",
    note="备注",
    melee_s="首近战确认秒",
    melee="近战到位",
    medic_s="夜莺确认秒",
    medic="夜莺到位",
    life_start="首帧耐久",
    life_min="最低可见耐久",
    lost="观察到的耐久下降",
    leak_s="首次耐久下降秒",
    attempts="放置派发",
    confirmed="到位确认",
    negative="未通过回执帧",
    retries="选向补发",
    order="确认顺序",
    model="模型",
    calls="调用次数",
    cost="已知费用元",
    unknown="用量未知",
    duration="启动至停止秒",
    video="主片",
    continuation="续片",
    battle="开战图",
    front="首近战回执图",
    healer="夜莺回执图",
    end="结算或失败图",
    events_sha256="事件摘要",
)


def metrics(events):
    first = next((e for e in events if e["event"] == "battle"), None)
    initial = first["hud"].get("life") if first else None
    if type(initial) is not int or initial <= 0:
        initial = None

    def offset(e):
        if first is None:
            return None
        require(e["t_ms"] >= first["t_ms"], "回执早于战斗")
        return round((e["t_ms"] - first["t_ms"]) / 1000, 3)

    ok = [e for e in events if e["event"] == "receipt" and e["ok"] is True]
    require(
        events[-1]["event"] == "end" and events[-1]["dispatched"] == [e["action"] for e in ok],
        "成功回执与结束记录不符",
    )
    life = []
    if initial:
        for e in events:
            if e["event"] not in {"view", "receipt"} or e["t_ms"] <= first["t_ms"]:
                continue
            value = (e["after"] if e["event"] == "receipt" else e["hud"]).get("life")
            if type(value) is int and 0 <= value <= initial:
                life.append((value, offset(e)))
    minimum = min((v for v, _ in life), default=None)
    melee = [e for e in ok if e["action"]["operator"] in MELEE]
    medic = [e for e in ok if e["action"]["operator"] == MEDIC]
    attempts = sum(e["event"] == "dispatch" and e["reason"].startswith("place-") for e in events)
    require(attempts >= len(ok), "成功回执超过放置派发数")
    return dict(
        melee_s=offset(melee[0]) if melee else None,
        melee=len(melee),
        medic_s=offset(medic[0]) if medic else None,
        medic=len(medic),
        life_start=initial,
        life_min=minimum,
        lost=initial - minimum if minimum is not None else None,
        leak_s=next((t for v, t in life if v < initial), None),
        attempts=attempts,
        confirmed=len(ok),
        negative=sum(e["event"] == "receipt" and e["ok"] is False for e in events),
        retries=sum(e["event"] == "direction_retry" for e in events),
        order=" → ".join(e["action"]["operator"] for e in ok),
        front=melee[0]["image"] if melee else None,
        healer=medic[0]["image"] if medic else None,
    )


def relative(path, out):
    return quote(Path(os.path.relpath(path, out)).as_posix(), safe="/.-_")


def screens(folder, events, result, stats, private, out):
    index = {}
    battle = None
    latest = None
    for e in events:
        if e["event"] == "frame":
            latest = e["image"]
            require(re.fullmatch(r"[0-9]{3,}-[a-z0-9-]+\.png", latest), "非法图像名")
            if private and int(latest.split("-")[0]) >= 34:
                break
            index[latest] = e["sha256"]
        elif e["event"] == "battle" and battle is None:
            battle = latest

    def link(name, roles):
        if not name:
            return None
        require(name in index and name.split("-", 1)[-1][:-4] in roles, "关键截图类别不符")
        path = folder / name
        require(path.resolve() == path and sha(path) == index[name], "关键截图缺失或摘要不符")
        return relative(path, out)

    stats.update(
        battle=link(battle, {"battle"}),
        front=link(stats["front"], {"feedback"}),
        healer=link(stats["healer"], {"feedback"}),
        end=link(result["settlement"], {"settlement", "failure"}),
    )


def video_links(folder, row, out, preview, seen):
    if not (folder / "video.json").is_file():
        require(preview, "缺少视频清单")
        return None, None
    meta = adb._manifest(folder, row)
    links = []
    for clip in meta["clips"]:
        path = folder / clip["filename"]
        require(path.resolve() == path and clip["sha256"] not in seen, "视频路径异常或录像重复")
        if not preview:
            require(sha(path) == clip["sha256"], "视频 SHA-256 不符")
        links.append(relative(path, out))
        seen.add(clip["sha256"])
    return links[0], links[1] if len(links) > 1 else None


def trial(root, doc, slot, index, out, preview, seen):
    fixed = root.name in {"fixed6", "edge3"}
    private = root.name == "formal28" and slot == "E1-E1"
    spec = doc["slots"][slot]
    folder = root / "runs" / slot
    require(folder.resolve() == folder, "局目录重定向")
    result = folder / "result.json"
    path = folder / "events.jsonl"
    row = study._read(result)
    require(
        row["slot"] == slot
        and row["group"] == spec["group"]
        and row["stage"] == spec["stage"]
        and row["started"]
        and row["events_sha256"] == sha(path)
        and row["mode"] == ("ark-fixed" if fixed else "ark-adb"),
        "登记身份或事件摘要不符",
    )
    if private:
        require(
            (slot, row["events_sha256"]) == adb._PRIVATE_TAIL
            and sha(result) == PRIVATE_RESULT
            and index == 9
            and row["outcome"] == "interrupted",
            "中断局身份不符",
        )
        # Populate the ranking cache without opening the original private tail.
        doc.setdefault("_adb_rows", {})[slot] = row
    if not preview:
        if root.name == "edge3":
            from . import edge_trial, fixed_practice

            with edge_trial.protocol():
                require(
                    root == edge_trial.ROOT.resolve() and fixed_practice._result(slot) == row,
                    "选向复核不符",
                )
        elif fixed:
            from . import fixed_practice

            require(
                fixed_practice.ROOT.resolve() == root and fixed_practice._result(slot) == row,
                "脚本重放结果与登记不符",
            )
        elif root.name in {"guide9", "repair3", "lanes3"}:
            from . import field_guide

            require(field_guide.derive(folder, spec, doc) == row, "补充组复算不符")
        elif not private:
            require(study._row(root, doc, slot) == row, "日志复算失败")
    events = study._timeline(path)
    stats = metrics(events)
    require(
        row["confirmed"] == stats["confirmed"]
        and row["actions"] == stats["attempts"]
        and events[-1]["api_calls"] == row["calls"]
        and events[-1]["api_micro"] == row["cost_micro_cny"],
        "派发、确认或调用统计不符",
    )
    require(not fixed or row["calls"] == row["cost_micro_cny"] == 0, "脚本出现模型调用")
    screens(folder, events, row, stats, private, out)
    video, extra = video_links(folder, row, out, preview, seen)
    note = TAKEOVER if private else "该局有人接管，不计自主通关。" if row["manual"] else ""
    if root.name == "round2c" and slot == "F1-00":
        from .partial_record import WARNING

        note = WARNING
    return dict(
        cohort=COHORTS[root.name][0],
        index=index,
        slot=slot,
        stage=row["stage"],
        phase=PHASES[spec.get("phase", "fixed")],
        group={"fixed6": "脚本", "guide9": "攻略", "repair3": "复测", "edge3": "拟合", "lanes3":"三路"}.get(root.name, row["group"]),
        generation=spec.get("generation") or None,
        policy=" · ".join(filter(None, [row.get("p_id"), row.get("e_id")])),
        status="接管中断" if private else "接管" if row["manual"] else OUTCOMES[row["outcome"]],
        stars=row["stars"],
        note=note,
        model=row.get("model") or "无",
        calls=row["calls"],
        cost=round(row["cost_micro_cny"] / 1_000_000, 6),
        unknown=row.get("unknown_usage", 0),
        duration=round(row["duration_ms"] / 1000, 3),
        video=video,
        continuation=extra,
        events_sha256=row["events_sha256"],
        **stats,
    ), row["source_sha256"]


def collect(runs, out, preview=False):
    rows = []
    pending = []
    sources, seen, logs = set(), set(), set()
    plans = []
    for name, (cohort, count, expected) in COHORTS.items():
        root = runs / name
        if preview and not (root / "study.json").exists():
            pending.append(f"{cohort} · 等待登记 {count} 局")
            continue
        doc = study._unlock(root / "study.json")
        require(
            study._digest(study._json(doc)) == expected and len(doc["slots"]) == count,
            f"{cohort} 排程不符",
        )
        if not preview:
            for slot in doc["slots"]:
                for filename in (
                    "result.json",
                    "events.jsonl",
                    "settings.json",
                    "ticket.json",
                    "recording.json",
                    "video.json",
                    "trial.mp4",
                ):
                    source = root / "runs" / slot / filename
                    require(
                        source.resolve() == source and source.is_file() and source.stat().st_size,
                        f"{cohort}/{slot} 缺少有效的 {filename}",
                    )
        plans.append((root, cohort, doc))
    for root, cohort, doc in plans:
        for i, slot in enumerate(doc["slots"], 1):
            if preview and not (root / "runs" / slot / "result.json").exists():
                pending.append(f"{cohort} · {slot} 等待结果")
                continue
            try:
                row, source = trial(root, doc, slot, i, out, preview, seen)
                require(source not in sources and row["events_sha256"] not in logs, "跨局证据重复")
                logs.add(row["events_sha256"])
                sources.add(source)
                rows.append(row)
                if not row["video"]:
                    pending.append(f"{cohort} · {slot} 等待视频")
            except (ValueError, TypeError, KeyError, IndexError, OSError) as exc:
                if not preview:
                    raise ValueError(f"{cohort}/{slot} 校验失败 · {exc}") from exc
                pending.append(f"{cohort} · {slot} 证据待复核")
    require(
        preview or (len(rows) == sum(v[1] for v in COHORTS.values()) and not pending), "需要两轮正式实验与五项补充实验的全部材料"
    )
    return dict(rows=rows, pending=pending, preview=preview, columns=CSV)


def run(out=None, preview=False):
    runs = Path("runs").resolve()
    out = Path(out or "runs/comparison").resolve()
    require(
        not out.exists()
        and not any(out.is_relative_to(runs / k) for k in COHORTS)
        and not out.is_relative_to(Path("data").resolve()),
        "必须指定独立的新输出目录",
    )
    require(not preview or out != runs / "comparison", "预览请用 --out 指定新目录")
    data = collect(runs, out, preview)
    page = html(data)
    out.mkdir(parents=True, exist_ok=False)
    with (out / "episodes.csv").open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(CSV.values())
        for row in data["rows"]:
            writer.writerow(
                (
                    "'" + v
                    if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@"))
                    else v
                )
                for v in (row[k] for k in CSV)
            )
    (out / "index.html").write_text(page, encoding="utf-8")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="新建目录，正式版默认 runs/comparison")
    parser.add_argument("--preview", action="store_true", help="展示现有完整结果，允许视频未就绪")
    args = parser.parse_args()
    try:
        data = run(args.out, args.preview)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(1, f"未生成仪表盘 · {exc}\n")
    print(
        json.dumps(
            dict(preview=args.preview, rows=len(data["rows"]), pending=data["pending"]),
            ensure_ascii=False,
        )
    )


def html(data):
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return TEMPLATE.replace("__DATA__", payload)


TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>明日方舟 · 演习对照</title>
<style>
:root{color-scheme:dark;--bg:#0a111b;--panel:#111c2b;--rule:#28374a;--soft:#a7b8cc;--mint:#62e4c0;--gold:#f5c774;--blue:#7cbaff;--red:#f6908c}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:#f1f6ff;font:14px/1.6 "Segoe UI","Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1550px;margin:auto;padding:22px clamp(12px,3vw,50px) 45px}
h1,h2,h3,p{margin:0}h1{font-size:clamp(28px,3vw,42px);line-height:1.3;letter-spacing:.04em}h2{font-size:17px}h3{font-size:15px}
a{color:var(--mint);text-decoration:none}button,select,input,.link{border:1px solid #3a4b60;border-radius:7px;padding:8px 11px;background:#152337;color:#e8f0fc;font:inherit;min-width:0}button,select,.link,summary{cursor:pointer}a:hover,button:hover,summary:hover{color:white;border-color:var(--mint)}button:focus-visible,input:focus-visible,select:focus-visible,a:focus-visible{outline:2px solid var(--mint);outline-offset:2px}
.header,.bar,.line,.pair,.actions{display:flex;align-items:center;gap:10px}.header,.bar,.line{justify-content:space-between}.actions{flex-wrap:wrap}.header{margin-bottom:15px}.brand{font-weight:650}.brand i{display:inline-block;width:12px;height:12px;background:var(--mint);transform:skewX(-22deg);box-shadow:6px 0 var(--bg),10px 0 var(--blue);margin-right:20px}
.small,small{font-size:12px;color:var(--soft)}.mint{color:var(--mint)}.gold{color:var(--gold)}.red{color:var(--red)}.blue{color:var(--blue)}
.hero{isolation:isolate;position:relative;background:#132437;min-height:163px;padding:26px 29px;overflow:hidden;border-radius:13px;border:1px solid #35455d}.hero:before,.hero:after{content:'';position:absolute;inset:0;z-index:-1}.hero:before{background:var(--cover) 100% 39%/64% auto no-repeat}.hero:after{background:linear-gradient(92deg,#16273c 0%,#15263afc 35%,#16283add 51%,#10233854 82%,#10233840)}
.hero p{margin-top:9px;color:#c0d0e0}.kicker{font:600 12px/1.5 Consolas,monospace;letter-spacing:.13em;color:var(--mint);margin-bottom:7px}.pill{background:#1a3041;padding:4px 10px;border-radius:5px;white-space:nowrap;font-size:12px}.hero .pill{display:inline-block;margin-left:8px;font-family:"Microsoft YaHei";letter-spacing:0}
.panel,.metrics{background:var(--panel);border:1px solid var(--rule);border-radius:12px}.panel{padding:18px 19px}.mt{margin-top:15px}.warn{padding:10px 15px;border-radius:8px;background:#332b21;color:var(--gold)}.warn p{margin-top:9px;font-size:12px}.primary{background:var(--mint);color:#09231e;font-weight:650;border-color:transparent}.primary:hover{background:#86f3d5;color:#152b28}
.controls{display:grid;grid-template-columns:1.5fr repeat(5,minmax(90px,1fr)) auto;align-items:end;gap:10px}
label{display:flex;gap:4px;flex-direction:column;font-size:12px;color:var(--soft)}input,select{font-size:13px;width:100%;height:39px}summary{color:var(--soft)}.advanced{margin-top:14px}.more{display:grid;grid-template-columns:repeat(6,minmax(100px,1fr));gap:10px;margin-top:10px}.metrics{display:grid;grid-template-columns:repeat(5,1fr);padding:17px 0}.metric{padding:0 20px;border-left:1px solid var(--rule)}.metric:first-child{border-left:0}.metric b{font-size:clamp(21px,2.2vw,32px);display:block;margin:0;font-weight:600;line-height:1.45}.metric em{font-style:normal;font-weight:400;font-size:15px;color:var(--soft)}.metric label{font-size:13px}
.charts{display:grid;grid-template-columns:1.05fr 1fr;gap:15px}.legend{display:inline-flex;gap:10px;flex-wrap:wrap;font-size:12px}.legend span:before{content:'';display:inline-block;width:8px;height:8px;border-radius:2px;background:currentColor;margin-right:4px}
.dist{display:grid;grid-template-columns:74px 1fr 134px;gap:13px;align-items:center;margin-top:15px}.dist>b{font-weight:500}.track{height:15px;background:#223044;border-radius:3px;overflow:hidden;display:flex;gap:2px}.track>i{display:block;background:var(--mint)}.track>.fail{background:var(--red)}.track>.stop{background:var(--gold)}.counts{text-align:right;font-family:Consolas,monospace;white-space:nowrap}.dist .counts span{display:inline-block;min-width:26px}
.compare{display:grid;grid-template-columns:40px repeat(3,minmax(0,1fr));gap:8px 10px;align-items:center;margin-top:11px}.compare b{font-weight:600}.compare small{margin-left:6px}.compare .chip{display:flex;gap:7px;align-items:center}.compare .mini{height:5px;flex:1;background:#26364a;min-width:18px}.mini i{display:block;height:100%;background:var(--blue)}.mini .script{background:var(--gold)}
.board{display:grid;grid-template-columns:minmax(0,1fr) minmax(310px,30%);gap:15px;align-items:start}.scroll{max-height:650px;overflow:auto;scrollbar-color:#35465a transparent}.records{padding:0;overflow:hidden}.records .bar{padding:15px 17px}table{border-collapse:separate;border-spacing:0;min-width:830px;width:100%;text-align:left;font-size:13px;white-space:nowrap}
td,th{border-top:1px solid var(--rule);padding:11px 10px}td:first-child,th:first-child{padding-left:17px}th{position:sticky;top:0;background:#192739;color:#bbcade;font-weight:500;z-index:1}th button,.slot{font:inherit;padding:0;border:0;background:none;color:inherit}.slot{font-weight:650;color:var(--blue)}td small{display:block;font-size:11px}
tbody tr{cursor:pointer}tbody tr:hover{background:#192b3d}tbody tr.selected{background:#18373d}tr.selected td:first-child{box-shadow:inset 3px 0 var(--mint)}.empty{padding:28px;color:var(--soft);text-align:center}.shot{display:block;position:relative}.shot img{display:block;width:100%;border-radius:7px;aspect-ratio:16/9;object-fit:contain;background:#080e17}.shot span{position:absolute;left:8px;bottom:7px;font-size:11px;padding:2px 6px;background:#0e1726df;color:white;border-radius:3px}
.links{display:flex;gap:8px;flex-wrap:wrap;font-size:12px;margin:11px 0}.links a{text-decoration:underline;text-underline-offset:3px}.inline{font-size:13px;line-height:1.6}.detail .line{padding:6px 0;border-bottom:1px solid var(--rule)}.detail .line b{font-weight:550}.detail .actions{margin:12px 0}.detail h2{overflow-wrap:anywhere}.link{display:inline-block}.detail .link{font-size:13px}.trail{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}.trail span{font-size:12px;padding:3px 7px;background:#213451;border-radius:5px}.detail .note{border-left:3px solid var(--gold);padding-left:10px;margin:12px 0;font-size:12px;color:var(--gold)}
.foot{font-size:13px;color:var(--soft);padding:18px 4px;line-height:1.8}.foot p{margin-top:5px}.muted{color:var(--soft)}.spaced{margin-top:9px}
@media(max-width:1150px){.board{grid-template-columns:1fr}.detail .shot{max-width:520px}.controls,.more{grid-template-columns:repeat(4,1fr)}.metric{padding:0 13px}.detail .line{max-width:700px}.charts{grid-template-columns:1fr 1fr}.dist{grid-template-columns:62px 1fr 100px;gap:7px}.compare{gap:7px}.compare small{margin-left:0}}
@media(max-width:850px){.charts{grid-template-columns:1fr}.metrics{grid-template-columns:repeat(3,1fr);row-gap:15px}.metric:nth-child(4){border:0}.controls,.more{grid-template-columns:repeat(3,1fr)}.hero:before{background-size:cover}.hero:after{background:linear-gradient(90deg,#16273cfa,#16273cad)}}
@media(max-width:540px){main{padding-top:12px}.brand,.header .link{font-size:12px}.panel{padding:13px}.records{padding:0}.controls,.more{grid-template-columns:1fr 1fr}.metrics{grid-template-columns:1fr 1fr}.metric:nth-child(odd){border:0}.metric:nth-child(4){border-left:1px solid var(--rule)}.hero{padding:19px 15px}.bar{flex-wrap:wrap}.legend{gap:6px}.primary{font-size:12px}.compare{grid-template-columns:28px repeat(3,minmax(0,1fr));font-size:12px}.compare .mini{display:none}.header .small{display:none}.hero .pill{margin-left:0}}
.hero p{display:flex;gap:9px 18px;flex-wrap:wrap}.hero p span{white-space:nowrap}
@media(max-width:540px){.hero p{font-size:12px;gap:6px 10px}}
@media(max-width:850px){.charts,.board{grid-template-columns:minmax(0,1fr)}.charts .panel,.board .panel,.dist .track{min-width:0}.compare .chip{min-width:0;flex-wrap:wrap}.line,.pair{flex-wrap:wrap}}@media(max-width:540px){.compare .chip{gap:3px 6px}.compare small{font-size:11px}.compare .chip small{white-space:nowrap}.header{flex-wrap:wrap}.dist{font-size:12px}.bar{gap:6px}.link{white-space:normal}}
</style></head>
<body>
<main>
<header class="header"><div class="brand"><i></i>明日方舟 <span class="small">　/　多模态 GUI Agent</span></div><div style="display:flex;flex-wrap:wrap;gap:8px 18px;justify-content:flex-end"><a href="../skill-pairs/index.html" class="link">同帧决策对照 ↗</a><a href="episodes.csv" class="link" download>下载完整 CSV ↓</a></div></header>
<section class="hero" id="hero"><div class="kicker">ARKNIGHTS　/　GUI AGENT <span class="pill" id="version"></span></div>
<h1>演习对照与逐局回放</h1><p id="intro"></p></section>
<div id="notice"></div>
<section class="panel mt">
<form id="filters">
<div class="controls">
<label>局号或干员<input type="search" id="q" placeholder="搜索局号、干员、策略"></label>
<label>轮次<select id="cohort"></select></label>
<label>关卡<select id="stage"></select></label>
<label>阶段<select id="phase"></select></label>
<label>组别<select id="group"></select></label>
<label>结局<select id="status"></select></label>
<button type="reset">重置筛选</button>
</div>
<details class="advanced"><summary>更多条件　·　部署时机、阵容、漏敌迹象、回执与调用</summary>
<div class="more">
<label>首近战确认上限 / 秒<input type="number" min="0" step="0.1" id="seconds" placeholder="不限"></label>
<label>近战 / 医疗到位<select id="roles"><option value="">不限</option><option value="both">两者均到位</option><option value="front">近战到位</option><option value="med">夜莺到位</option><option value="nofront">近战未确认</option><option value="nomed">夜莺未确认</option></select></label>
<label>耐久下降<select id="leak"><option value="">不限</option><option value="drop">有下降</option><option value="stable">未见下降</option><option value="na">读数不足</option></select></label>
<label>放置回执<select id="receipt"><option value="">不限</option><option value="pass">全部确认</option><option value="missing">有未确认</option><option value="retry">发生补发</option><option value="none">没有派发</option></select></label>
<label>模型调用上限 / 次<input type="number" min="0" id="calls" placeholder="不限"></label>
<label>已知费用上限 / 元<input type="number" min="0" step="0.001" id="cost" placeholder="不限"></label>
</div>
</details>
</form></section>
<div class="metrics mt" id="metrics" aria-live="polite"></div>
<div class="charts mt">
<section class="panel">
<div class="bar"><h2>筛选结果分布</h2><div class="legend"><span class="mint">胜利</span><span class="red">失败</span><span class="gold">中断 / 接管</span></div></div>
<div id="distribution"></div>
</section>
<section class="panel"><div class="bar"><h2>固定脚本对照</h2><small>相同关卡 · 全部已登记结果</small></div>
<div style="overflow:auto"><div id="comparison" class="compare"></div></div>
<p class="small spaced">胜局 / 启动局　·　首近战确认中位秒数。固定脚本零模型调用。第二轮含多种策略，合计仅描述样本组成。</p>
</section>
</div>
<section class="board mt">
<div class="panel records"><div class="bar"><h2>逐局记录　<small id="count"></small></h2><button id="save" class="primary">导出筛选 CSV ↓</button></div>
<div class="scroll"><table><thead><tr id="thead"></tr></thead><tbody id="tbody"></tbody></table></div></div>
<aside class="panel detail" id="detail" aria-live="polite"></aside>
</section>
<footer class="foot">
<details open><summary>数据口径与例外</summary>
<p>首近战和夜莺到位时间以首次记录战场为零点，取成功部署回执的时间差。近战包括地面先锋、近卫及重装。到位表示曾获确认，不保证此后仍在场。放置次数按拖动派发计，选向补发不会重复计算。</p>
<p>仅把战场记录中的耐久下降视为漏敌迹象。下降点数不等于漏敌人数。未见下降仍可能存在采样空档，缺少开场或后续耐久读数时显示横线。</p>
<p>已知费用按回执微元求和，不含局间变异。中断及接管计入启动局分母。首轮第 9 局在结算双帧确认前发生接管，未计自主通关，隐私尾段不公开。</p>
<p>两轮关卡、队伍与规则不同。固定脚本只按预定顺序尝试。攻略增强组另行登记，3-1 改用了更靠内的地面候选。工程复测使用观察过的 2-4 画面改进，单列于分布与逐局表。选向复测沿用固定脚本，只增加裁切白框识别。三路复测在观察 3-1 的结果后调整候选和朝向。对照按关卡描述，不推断因果。顶部筛选作用于统计和列表，固定脚本对照保留相同关卡的全部结果。</p>
</details></footer>
</main>
<script id="records" type="application/json">__DATA__</script>
<script>
'use strict';
const $=id=>document.getElementById(id);
const {rows,pending,preview,columns}=JSON.parse($('records').textContent);
const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const groups=['第一轮','第二轮','固定脚本','攻略增强','工程复测','选向复测','三路复测'];
const fmt=(v,d=1)=>v==null?'—':v.toFixed(d);
const sum=(a,k)=>a.reduce((s,r)=>s+(r[k]??0),0);
const wins=a=>a.filter(r=>r.status==='胜利').length;
const median=(a,k)=>{const s=a.map(r=>r[k]).filter(x=>x!=null).sort((x,y)=>x-y), n=s.length;
 return n?(s[Math.floor((n-1)/2)]+s[Math.floor(n/2)])/2:null};
const ratio=(a,b)=>b?fmt(a*100/b)+'%':'—';
const tick=(c,k)=>c===k?' selected':'';
const col=s=>s==='胜利'?'mint':s==='失败'?'red':'gold';
const flt=['cohort','stage','phase','group','status'];
const cover=rows.find(r=>r.front)?.front??rows.find(r=>r.battle)?.battle;
if(cover)$('hero').style.setProperty('--cover','url("'+cover+'")');
$('version').textContent=preview?'进度预览':'离线报告';
$('intro').innerHTML=groups.map((k,i)=>'<span>'+k+' '+rows.filter(r=>r.cohort===k).length+'/'+[28,28,6,9,3,3,3][i]+' 局</span>').join('');
if(preview)$('notice').innerHTML='<details class="warn mt"><summary>预览中　·　'+pending.length+' 项待补齐　·　录像仅检查清单与大小，点击查看进度</summary><p>'+pending.map(esc).join('　 /　 ')+'</p></details>';
for(const k of flt){
 const values=[...new Set(rows.map(r=>r[k]))]; if(k==='group'||k==='stage')values.sort();
 $(k).innerHTML='<option value="">全部</option>'+values.map(v=>'<option>'+esc(v)+'</option>').join('');
}
const heads=[['slot','局号 / 阶段'],['stage','关卡'],['status','结局'],['melee_s','首近战 / 秒'],['medic_s','医疗 / 秒'],['lost','耐久降'],['confirmed','确认 / 派发'],['calls','调用'],['cost','费用 / 元']];
let chosen=rows[0],filtered=[],sortKey='',asc=true;
function matches(r){
 if(!flt.every(k=>!$(k).value||$(k).value===r[k])) return false;
 const q=$('q').value.trim().toLowerCase();
 if(q&&![r.slot,r.order,r.policy,r.group,r.stage].join(' ').toLowerCase().includes(q)) return false;
 for(const [f,k] of [['seconds','melee_s'],['calls','calls'],['cost','cost']]){
  if($(f).value!==''&&(r[k]==null||r[k]>Number($(f).value)))return false;
 }
 const role=$('roles').value, leak=$('leak').value, rec=$('receipt').value;
 return (!role||({both:r.medic&&r.melee,front:r.melee,med:r.medic,nofront:!r.melee,nomed:!r.medic})[role])
 &&(!leak||({drop:r.lost>0,stable:r.lost===0,na:r.lost==null})[leak])
 &&(!rec||({pass:r.attempts>0&&r.confirmed===r.attempts,missing:r.confirmed<r.attempts,retry:r.retries,none:!r.attempts})[rec]);
}
function metrics(a){
 const attempts=sum(a,'attempts'), ok=sum(a,'confirmed'), seen=a.filter(r=>r.melee_s!=null).length;
 const metric=(name,value,detail,cl='')=>`<div class="metric"><label>${name}</label><b class="${cl}">${value}</b><small>${detail}</small></div>`;
 const calls=sum(a,'calls'), cost=sum(a,'cost');
 $('metrics').innerHTML=[
  metric('筛选胜局占比',ratio(wins(a),a.length),wins(a)+' 胜 / '+a.length+' 局'+(new Set(a.map(r=>r.cohort)).size>1?' · 多组混合':''),'mint'),
  metric('首近战确认中位数',fmt(median(a,'melee_s'))+'<em> 秒</em>',seen+' 局有近战回执'),
  metric('确认部署',ok+'<em> / '+attempts+'</em>','夜莺到位 '+a.filter(r=>r.medic).length+' 局','blue'),
  metric('观察到耐久下降',a.filter(r=>r.lost>0).length+'<em> 局</em>','读数不足 '+a.filter(r=>r.lost==null).length+' 局','gold'),
  metric('模型调用与已知费用',calls+'<em> 次</em>','¥ '+fmt(cost,6)+(sum(a,'unknown')?' · 部分未知':''))
 ].join('');
 $('distribution').innerHTML=groups.map(g=>{
  const b=a.filter(r=>r.cohort===g),w=wins(b),l=b.filter(r=>r.status==='失败').length,stop=b.length-w-l;
  const bar=(v,c)=>v?'<i class="'+c+'" style="flex:'+v+'"></i>':'';
  return `<div class="dist"><b>${g}</b><div class="track" aria-label="${w}胜 ${l}负 ${stop}中断">${bar(w,'')}${bar(l,'fail')}${bar(stop,'stop')}</div><div class="counts"><span class="mint">${w}</span><span class="red">${l}</span><span class="gold">${stop}</span></div></div>`;
 }).join('');
}
function comparison(){
 let content='<small>关卡</small><span class="blue">第二轮智能体</span><span class="gold">固定脚本</span><span class="mint">攻略增强</span>';
 for(const stage of ['2-2','2-4']){
  content+='<b>'+stage+'</b>';
  for(const g of groups.slice(1,4)){
   const a=rows.filter(r=>r.stage===stage&&r.cohort===g);
   content+=a.length?`<div class="chip"><b>${wins(a)}/${a.length}</b><span class="mini"><i class="${g==='固定脚本'?'script':''}" style="width:${wins(a)*100/a.length}%"></i></span><small>${fmt(median(a,'melee_s'))} s</small></div>`:'<span class="muted">待补齐</span>';
  }
 }
 $('comparison').innerHTML=content;
}
function detail(r){
 const el=$('detail');
 if(!r){el.innerHTML='<p class="empty">没有匹配的记录，请调整筛选条件。</p>';return}
 const shot=r.front||r.battle||r.end;
 const link=(path,label,cls='')=>path?`<a class="${cls}" href="${esc(path)}" target="_blank" rel="noopener">${label} ↗</a>`:'';
 const line=(label,value)=>`<div class="line"><span class="small">${label}</span><b>${value}</b></div>`;
 const drop=r.lost==null?'读数不足':r.lost?r.lost+' 点 · '+fmt(r.leak_s)+' 秒':'未见下降';
 el.innerHTML=`<div class="bar"><h2>${esc(r.slot)}</h2><span class="pill ${col(r.status)}">${r.status} ${r.stars?'★'.repeat(r.stars):''}</span></div>
 <p class="small">${r.cohort}　第 ${r.index} 局　·　${r.stage}　·　${r.phase} ${r.group==='脚本'?'':r.group}　${esc(r.policy)}</p>
 ${r.note?'<p class="note">'+esc(r.note)+'</p>':''}
 ${shot?'<a class="shot mt" target="_blank" rel="noopener" href="'+esc(shot)+'"><img alt="关键截图" src="'+esc(shot)+'"><span>'+(r.front?'首近战回执':r.battle?'开战':'结算')+' ↗</span></a>':''}
 <div class="actions">${r.video?link(r.video,'播放主片','link primary'):'<small class="gold">等待录像</small>'}${link(r.continuation,'播放续片','link')}</div>
 <div class="links">${link(r.battle,'开战')}${link(r.front,'近战回执')}${link(r.healer,'夜莺回执')}${link(r.end,'结束画面')}</div>
   <div class="links">${link('../action-walk/index.html#'+r.events_sha256.slice(0,16)+'/0','逐步查看决策与手势','link primary')}</div>
   <h3>部署确认顺序</h3><div class="trail">${r.order?r.order.split(' → ').map((x,i)=>'<span>'+(i+1)+' '+esc(x)+'</span>').join(''):'<small>没有成功回执</small>'}</div>
 <div class="inline spaced">
 ${line('近战 / 医疗到位',r.melee+' / '+r.medic)}
 ${line('耐久下降 / 首次读到',drop)}
 ${line('未通过的回执帧 / 选向补发',r.negative+' / '+r.retries)}
 ${line('模型',esc(r.model))}
 ${line('已知费用','¥ '+fmt(r.cost,6)+(r.unknown?' · 部分未知':''))}
 ${line('时长 / 调用',fmt(r.duration)+' 秒 · '+r.calls+' 次')}
 </div>`;
}
function render(){
 filtered=rows.filter(matches);
 if(sortKey)filtered.sort((a,b)=>{
  const x=a[sortKey],y=b[sortKey];
  if(x==null||y==null)return (x==null)-(y==null);
  return (asc?1:-1)*(typeof x==='number'?x-y:x.localeCompare(y,'zh-CN',{numeric:true}));
 });
 if(!filtered.includes(chosen))chosen=filtered[0];
 $('count').textContent=filtered.length+' / '+rows.length+' 局';
 $('save').disabled=!filtered.length;metrics(filtered);detail(chosen);
 $('thead').innerHTML=heads.map(([k,t])=>`<th aria-sort="${sortKey===k?(asc?'ascending':'descending'):'none'}"><button data-key="${k}">${t} ${sortKey===k?(asc?'↑':'↓'):'↕'}</button></th>`).join('');
 $('tbody').innerHTML=filtered.map((r,i)=>`<tr data-row="${i}" class="${tick(r,chosen)}">
 <td><button class="slot">${esc(r.slot)}</button><small>${r.cohort} · ${r.phase}${r.generation?' '+r.generation:''}</small></td>
 <td>${r.stage}</td><td class="${col(r.status)}">${r.status}<small>${r.stars?'★'.repeat(r.stars):''}</small></td>
 <td>${fmt(r.melee_s)}</td><td>${fmt(r.medic_s)}</td><td class="${r.lost?'gold':''}">${r.lost??'—'}</td>
 <td>${r.confirmed} / ${r.attempts}</td><td>${r.calls}</td><td>${fmt(r.cost,6)}${r.unknown?'*':''}</td></tr>`).join('')||'<tr><td colspan="9" class="empty">没有匹配记录</td></tr>';
}
$('filters').addEventListener('input',render);
$('filters').addEventListener('submit',e=>e.preventDefault());
$('filters').addEventListener('reset',()=>{asc=true;sortKey='';setTimeout(render,0)});
$('thead').addEventListener('click',e=>{
 const key=e.target.closest('button')?.dataset.key;if(!key)return;asc=sortKey===key?!asc:true;sortKey=key;render();
});
$('tbody').addEventListener('click',e=>{
 const tr=e.target.closest('tr[data-row]');if(!tr)return;
 chosen=filtered[Number(tr.dataset.row)];document.querySelector('tr.selected')?.classList.remove('selected');
 tr.classList.add('selected');detail(chosen);
 if(innerWidth<=1150)$('detail').scrollIntoView({block:'start',behavior:'smooth'});
});
$('save').addEventListener('click',()=>{
 const cell=x=>{let v=String(x??'');if(/^[\s]*[=+@-]/.test(v))v="'"+v;return '"'+v.replace(/"/g,'""')+'"'};
 const matrix=[Object.values(columns),...filtered.map(r=>Object.keys(columns).map(k=>r[k]))];
 const csv='\ufeff'+matrix.map(row=>row.map(cell).join(',')).join('\r\n')+'\r\n';
 const a=document.createElement('a');a.download='筛选记录.csv';a.href=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));
 a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000);
});
comparison();render();
</script></body></html>"""


if __name__ == "__main__":
    main()
