"""只读复核正式 ADB 实验，在独立的新目录输出统计。无设备、网络、录像转码。"""

import argparse
import hashlib
import json
from collections import Counter
from math import comb, sqrt
from pathlib import Path
from statistics import NormalDist, mean, median, quantiles

from ark import adb_study, study

PHASES = {"base": "基础", "transfer": "迁移", "train": "训练", "test": "冻结测试"}
ERRORS = (ValueError, KeyError, TypeError, IndexError, OSError)


def wilson(wins, n):
    """单个二项比例的双侧 Wilson 95% 区间，单位为比例。"""
    if not 0 <= wins <= n:
        raise ValueError("胜局数越界")
    if not n:
        return None
    z = NormalDist().inv_cdf(0.975)
    mid = (wins + z * z / 2) / (n + z * z)
    span = z * sqrt(wins * (1 - wins / n) + z * z / 4) / (n + z * z)
    return [mid - span if wins else 0.0, mid + span if wins < n else 1.0]


def fisher(e_wins, e_n, f_wins, f_n):
    """固定边际，累加概率不高于观察表的所有 2×2 表。用整数比较，保留等概率表。"""
    if not (0 <= e_wins <= e_n and 0 <= f_wins <= f_n):
        raise ValueError("胜局数越界")
    if not e_n or not f_n:
        return None
    total = e_wins + f_wins
    observed = comb(e_n, e_wins) * comb(f_n, f_wins)
    weights = (
        comb(e_n, i) * comb(f_n, total - i) for i in range(max(0, total - f_n), min(e_n, total) + 1)
    )
    return sum(w for w in weights if w <= observed) / comb(e_n + f_n, total)


def _latency(name, values):
    p95 = quantiles(values, n=100, method="inclusive")[94] if len(values) > 1 else None
    return {
        name + "_n": len(values),
        name + "_mean_ms": mean(values) if values else None,
        name + "_p50_ms": median(values) if values else None,
        name + "_p95_ms": values[0] if len(values) == 1 else p95,
    }


def _timings(events):
    # A 组复用开局计划时仍产生 decision 事件，不能将它计为新推理或零时延。
    decisions = [e["trace"] for e in events if e["event"] == "decision"]
    errors = [e.get("trace", {}) for e in events if e["event"] == "input_stop"]
    batches = [t for t in decisions + errors if t.get("calls", 0) > 0]
    wall = [t.get("elapsed_ms") for t in batches]
    requests = [r["usage"]["elapsed_ms"] for t in batches for r in t["roles"].values()]
    return dict(
        decision_events=len(decisions),
        decisions=sum(t["calls"] > 0 for t in decisions),
        model_batches=len(batches),
        _batch=[v for v in wall if type(v) is int and v >= 0],
        _request=requests,
    )


def _checked(root, doc, slot, settings):
    # study.report 会回写原目录。此处使用其同一轮局票、冻结、原图和事件复算逻辑。
    folder = root / "runs" / slot
    row = dict(study._row(root, doc, slot))
    config = study._read(study._artifact(folder, "settings.json"))
    if study._digest(study._json(config)) != row["settings_sha256"]:
        raise ValueError("复算期间设置改变")
    for stage, previous in settings.items():
        study._same_settings(previous, config, stage == row["stage"])
    path = study._artifact(folder, row["events"])
    row.update(_timings(study._timeline(path)))
    if hashlib.sha256(path.read_bytes()).hexdigest() != row["events_sha256"]:
        raise ValueError("复算期间事件改变")
    row["video_status"] = adb_study.media_status(folder, row)
    row["autonomous_win"] = row["started"] and not row["manual"] and row["outcome"] == "win"
    row["status"] = "manual" if row["manual"] else row["outcome"]
    notes = list(row["failures"])
    if row["manual"]:
        notes.append("人工接管")
    if row["invalid"]:
        notes.append("存在失效提案或未核实动作")
    if row["autonomous_win"] and row["stars"] is None:
        notes.append("胜局星数未知")
    if row["autonomous_win"] and not row["confirmed"]:
        notes.append("胜局无已确认部署")
    if row["unknown_usage"]:
        notes.append("部分请求缺少用量")
    if row["model_batches"] != len(row["_batch"]):
        notes.append("部分批次缺少有效延迟")
    row["notes"] = "、".join(notes)
    settings[row["stage"]] = config
    return row


def _aggregate(episodes):
    rows = [r for r in episodes if r.get("started")]
    wins = [r for r in rows if r["autonomous_win"]]
    stars = [r["stars"] for r in wins if r["stars"] is not None]
    data = study.summarize(rows)
    data.update(
        planned=len(episodes),
        stars_known=len(stars),
        stars_unknown=len(wins) - len(stars),
        three_star_wins=stars.count(3),
        mean_stars=mean(stars) if stars else None,
        pending_video=sum(r["video_status"] == "pending" for r in rows),
        win_wilson95=wilson(len(wins), len(rows)),
    )
    for field in (
        "decisions",
        "decision_events",
        "model_batches",
        "calls",
        "actions",
        "confirmed",
        "unknown_usage",
    ):
        data[field] = sum(r[field] for r in rows)
        data["mean_" + field] = data[field] / len(rows) if rows else None
    for kind in ("batch", "request"):
        data.update(_latency(kind, [t for r in rows for t in r["_" + kind]]))
    return data


def _primary(episodes):
    """只接受 study._row 已对两组冻结结果、训练计分及各局身份复核过的测试局。"""
    tests = [r for r in episodes if r["phase"] == "test"]
    output = dict(
        ready=False,
        groups={},
        same_policy_hashes=None,
        delta_pp=None,
        fisher_two_sided_p=None,
        reason="两组均需完整、通过复算的两代训练及各三局冻结测试。",
    )
    if len(tests) != 6 or len({r["stage"] for r in tests}) != 1:
        return output
    for group in ("E", "F"):
        training = [
            r
            for r in episodes
            if r["phase"] == "train" and r["group"] == group and r.get("started")
        ]
        part = [r for r in tests if r["group"] == group and r.get("started")]
        if Counter(r["generation"] for r in training) != {1: 4, 2: 4} or len(part) != 3:
            return output
        hashes = {(r["p_hash"], r["e_hash"]) for r in part}
        if len(hashes) != 1 or not all(next(iter(hashes))):
            output["reason"] = "测试策略摘要缺失或组内不一致。"
            return output
        stats = study.summarize(part)
        n, w = stats["started"], stats["wins"]
        output["groups"][group] = dict(
            slots=[r["slot"] for r in part],
            wins=w,
            started=n,
            win_rate=stats["win_rate"],
            wilson95=wilson(w, n),
            **{k: part[0][k] for k in ("p_id", "p_hash", "e_id", "e_hash")},
        )
    e, f = output["groups"]["E"], output["groups"]["F"]
    same = all(e[k] == f[k] for k in ("p_hash", "e_hash"))
    output.update(
        ready=True,
        stage=tests[0]["stage"],
        same_policy_hashes=same,
        delta_pp=(f["win_rate"] - e["win_rate"]) * 100,
        fisher_two_sided_p=fisher(e["wins"], e["started"], f["wins"], f["started"]),
        reason="两组冻结的 P、E 策略哈希均相同，胜率差不可归因于策略或进化方法。"
        if same
        else "两组冻结策略摘要不同。每组仅三局，无法据此断言某种进化方法更优。",
    )
    return output


def analyze(root):
    root = Path(root).resolve()
    doc = study._unlock(root / "study.json")
    if doc.get("backend") != "adb" or len(doc["slots"]) != 28:
        raise ValueError("需要 ark.study 登记的 28 局 ADB 计划")
    run_dir = root / "runs"
    episodes, settings = [], {}
    for slot, spec in doc["slots"].items():
        folder = run_dir / slot
        if folder.resolve().parent != run_dir.resolve() or folder.name != slot:
            raise ValueError("登记目录越界")
        row = dict(
            slot=slot, **{k: spec[k] for k in ("phase", "group", "stage", "generation", "axis")}
        )
        if not (folder / "result.json").is_file():
            row.update(
                status="incomplete" if folder.exists() else "missing", notes="缺少已登记结果"
            )
        else:
            try:
                row.update(_checked(root, doc, slot, settings))
            except ERRORS as exc:
                why = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
                row.update(status="invalid", notes=why.replace(str(root), ".")[:180])
        episodes.append(row)
    sources = Counter(r["source_sha256"] for r in episodes if r.get("started"))
    for row in episodes:
        if row.get("started") and sources[row["source_sha256"]] > 1:
            kept = {k: row[k] for k in ("slot", "phase", "stage", "group", "generation", "axis")}
            row.clear()
            row.update(kept, status="invalid", notes="多局共用同一原始录像摘要")
    keys = ("phase", "stage", "group", "generation")
    split = {}
    for row in episodes:
        split.setdefault(tuple(row[k] for k in keys), []).append(row)
    result = dict(
        model=doc["model"],
        plan_sha256=study._read(root / "study.json")["sha256"],
        ignored=sorted(
            p.name for p in run_dir.iterdir() if p.is_dir() and p.name not in doc["slots"]
        ),
        missing=[r["slot"] for r in episodes if r["status"] in ("missing", "incomplete")],
        invalid_evidence=[r["slot"] for r in episodes if r["status"] == "invalid"],
        pending_video=[r["slot"] for r in episodes if r.get("video_status") == "pending"],
        totals=_aggregate(episodes),
        groups=[
            dict(zip(keys, key, strict=True)) | _aggregate(part) for key, part in split.items()
        ],
        primary=_primary(episodes),
        episodes=episodes,
    )
    for row in episodes:
        if row.get("started"):
            for kind in ("batch", "request"):
                row.update(_latency(kind, row.pop("_" + kind)))
    return result


def _num(value, digits=2):
    return "—" if value is None else f"{value:.{digits}f}"


def _key(row):
    label = PHASES[row["phase"]]
    if row["phase"] == "train":
        label += f"第{row['generation']}代"
    return f"{label} | {row['stage']} | {row['group']}"


def markdown(data):
    total = data["totals"]
    primary = data["primary"]
    lines = [
        "# 明日方舟正式演习统计",
        "",
        f"登记 {total['planned']} 局，复核通过并启动 {total['started']} 局，"
        f"缺少结果 {len(data['missing'])} 局，证据异常 {len(data['invalid_evidence'])} 局。"
        f"模型为 {data['model']}。仅纳入登记局号，调试与复测不参与统计。",
        "",
        "## 主比较 · 冻结后的留出测试",
        "",
    ]
    if primary["ready"]:
        lines += [
            f"关卡 {primary['stage']}。自主胜率差 F − E 为 {primary['delta_pp']:+.2f} 个百分点，"
            f"Fisher 双侧精确检验 p = {primary['fisher_two_sided_p']:.4f}。",
            "",
            "| 组 | 自主胜局 / 启动 | 胜率 | Wilson 95% 区间 | 空间规则 | 资源规则 |",
            "|---|---:|---:|---:|---|---|",
        ]
        for group, row in primary["groups"].items():
            lo, hi = row["wilson95"]
            lines.append(
                f"| {group} | {row['wins']} / {row['started']} | {row['win_rate']:.1%} | "
                f"{lo:.1%}–{hi:.1%} | {row['p_id']} · {row['p_hash'][:12]} | {row['e_id']} · {row['e_hash'][:12]} |"
            )
        lines += [
            "",
            "区间针对各组胜率。检验以自主胜利和其余启动局构成列联表。"
            "同一关卡、队伍和设备下的重复观测未必独立，区间与检验仅作描述。"
            "表中仅显示摘要前 12 位，完整哈希见 JSON。",
            "",
        ]
    else:
        lines += ["主比较暂不计算。", ""]
    lines += [
        "**" + primary["reason"] + "**",
        "",
        "## 分阶段与分组结果",
        "",
        "自主胜局和完整结算均排除人工接管。接管及中断仍计入启动分母。"
        "训练按代单列，不混入留出比较。星级只统计有可靠星数的自主胜局。",
        "",
        "| 阶段 | 关卡 | 组 | 启动/计划 | 自主胜局（胜率） | 完整结算 | 首次部署成功 | 接管 | 中断 | 三星/已知星数 | 平均星级 |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in data["groups"]:
        wins = f"{r['wins']}（{r['win_rate']:.1%}）" if r["started"] else "—"
        stars = f"{r['three_star_wins']}/{r['stars_known']}" if r["stars_known"] else "—"
        lines.append(
            f"| {_key(r)} | {r['started']}/{r['planned']} | {wins} | {r['completed']} | "
            f"{r['first_deploy_ok']} | {r['manual']} | {r['interrupted']} | "
            f"{stars} | {_num(r['mean_stars'])} |"
        )
    lines += [
        "",
        "## 决策、部署与成本",
        "",
        "前四项是每启动局均值。一次成功返回的模型批次计一次决策，双角色各计一次 API 请求。"
        "复用开局计划不增加模型决策数。部署尝试按放置拖动计，确认须有对应的视觉回执。",
        "",
        "| 阶段 | 关卡 | 组 | 模型决策 | API 请求 | 部署尝试 | 部署确认 | 每局秒数 | 组内费用合计（元） | 未知用量请求 |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in data["groups"]:
        means = " | ".join(
            _num(r["mean_" + k]) for k in ("decisions", "calls", "actions", "confirmed")
        )
        sec = r["duration_mean_ms"] / 1000 if r["started"] else None
        cost = _num(r["cost_micro_cny"] / 1e6, 6) if r["started"] else "—"
        lines.append(f"| {_key(r)} | {means} | {_num(sec)} | {cost} | {r['unknown_usage']} |")
    lines += [
        "",
        f"已复核局合计请求 {total['calls']} 次，已知回执按项目计价口径估计为 "
        f"{total['cost_micro_cny'] / 1e6:.6f} 元。另有 {total['unknown_usage']} 次请求的用量未知。"
        "该金额只计局内已知用量，不含局间变异和调试，实际扣费以平台账单为准。"
        "时长起点为派发演习启动，终点为日志结束。",
        "",
        "## 模型延迟实测",
        "",
        "单位为毫秒。批次耗时取 trace.elapsed_ms，含有耗时记录的失败批次。"
        "单请求耗时取各角色回执的 usage.elapsed_ms。双角色并发，不能累加为等待时间。"
        "按原始观测汇集，P95 用包含端点的线性插值。缺测保留为空。",
        "",
        "| 阶段 | 关卡 | 组 | 有耗时/全部批次 | 批次均值 | 批次 P50 | 批次 P95 | 有耗时/全部请求 | 请求均值 | 请求 P50 | 请求 P95 |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in data["groups"]:
        cells = []
        for kind, field in (("batch", "model_batches"), ("request", "calls")):
            cells.append(f"{r[kind + '_n']}/{r[field]}" if r[field] else "—")
            cells.extend(_num(r[f"{kind}_{metric}_ms"], 1) for metric in ("mean", "p50", "p95"))
        lines.append(f"| {_key(r)} | " + " | ".join(cells) + " |")
    lines += ["", "## 缺失和异常", ""]
    for key, title in (
        ("missing", "缺少结果"),
        ("invalid_evidence", "证据复算未通过"),
        ("ignored", "未登记目录，已排除"),
        ("pending_video", "录像待就绪"),
    ):
        lines.append(f"- {title}　" + ("、".join(data[key]) or "无"))
    for row in data["episodes"]:
        if row["notes"] and row["slot"] not in data["missing"]:
            lines.append(f"- {row['slot']}　{row['notes']}")
    lines += [
        "",
        "复算使用局票、配置、事件、原图摘要和结算裁剪，录像状态仅表示文件是否就绪。"
        "完整视频核验另见 ark.study verify-media。末次 HUD 可能早于结算。",
        "",
        "[逐局明细](episodes.csv) · [分组表](groups.csv) · [完整统计](report.json)",
    ]
    return "\n".join(lines) + "\n"


def _table(rows):
    fields = dict.fromkeys(k for row in rows for k in row)

    def value(v):
        return json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v

    return [{k: value(row.get(k)) for k in fields} for row in rows]


def run(root, out):
    root, out = Path(root).resolve(), Path(out).resolve()
    if out.is_relative_to(root):
        raise ValueError("统计输出须位于实验目录之外")
    if out.exists():
        raise FileExistsError("输出目录已存在，请使用新的独立路径")
    data = analyze(root)
    out.mkdir(parents=True, exist_ok=False)
    (out / "report.json").write_text(study._json(data), encoding="utf8")
    (out / "report.md").write_text(markdown(data), encoding="utf8")
    for name in ("episodes", "groups"):
        study._csv(out / (name + ".csv"), _table(data[name]))
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = run(args.root, args.out)
    print(
        json.dumps(
            {k: result[k] for k in ("totals", "primary", "missing", "invalid_evidence")},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 2 if result["invalid_evidence"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
