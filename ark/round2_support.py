"""两轮正式 ADB 演习的离线部署复核。只读登记材料，在新目录写入独立报表。"""

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from ark import formal_stats, study

MELEE = {"山", "风笛", "棘刺", "煌", "塞雷娅", "红豆", "玫兰莎", "讯使", "蛇屠箱"}
RANGED = {"克洛丝", "炎熔", "能天使", "艾雅法拉"}
MEDIC = "夜莺"
VECTORS = {"right": (1, 0), "left": (-1, 0), "up": (0, -1), "down": (0, 1)}
FACES = {"right": "右", "left": "左", "up": "上", "down": "下"}
STATUS = {
    "win": "自主胜利",
    "loss": "失败",
    "manual": "接管",
    "interrupted": "中断",
    "missing": "缺少结果",
    "incomplete": "未完成",
    "invalid": "证据异常",
}
GROUP_KEYS = ("round", "phase", "generation", "stage", "group")
IDENTITY = dict(round="轮次", phase="阶段", generation="代次", stage="关卡", group="组别")
BASE = IDENTITY | dict(slot="局号", status="程序结果")
COUNTS = dict(
    attempts="尝试",
    confirmed="确认",
    unconfirmed="未验收",
    melee="近战",
    ranged="远程输出",
    medic="夜莺",
    unclassified="未分类",
    negative="未通过的回执帧",
    recovered="曾未通过后确认的尝试",
    retries="选向重试",
    stale="派发前失效",
    no_place="未放置",
    stops="停止输入事件",
    pairs="夜莺与队友配对",
    hits="几何覆盖配对",
    melee_pairs="夜莺与近战配对",
    melee_hits="几何覆盖近战配对",
    ranged_pairs="夜莺与远程输出配对",
    ranged_hits="几何覆盖远程输出配对",
    role_order="前三位依次近战远程医疗的局数",
    trios="近战远程夜莺均确认的局数",
    dual="夜莺几何覆盖近战和远程的局数",
    prior_dual="夜莺覆盖先前已确认近战和远程的局数",
    prior_hits="先于夜莺确认且被覆盖的近战",
    later_hits="晚于夜莺确认且被覆盖的近战",
)
EPISODE = (
    BASE
    | dict(
        order="确认序列",
        path="确认格位与指令方向",
        first_melee="首个近战确认序号",
        first_medic="夜莺确认序号",
        covered="几何覆盖的队友",
        missed="几何范围外的队友",
        faults="未验收明细",
        issues="程序异常标签",
    )
    | COUNTS
    | dict(events_sha256="事件摘要")
)
GROUP = (
    IDENTITY
    | dict(
        planned="登记局",
        started="复验启动局",
        wins="自主胜局",
        interrupted="中断局",
        manual="接管局",
        first_is_melee="近战首位局",
        with_melee="有近战局",
        with_medic="有夜莺局",
        both="两者同局",
        with_hit="覆盖近战局",
        with_unconfirmed="有未验收局",
    )
    | COUNTS
)
ACTION = BASE | dict(
    attempt="尝试序号",
    seq="确认序号",
    name="干员",
    role="类别",
    x="列",
    y="行",
    face="指令方向",
    result="最终状态",
    sent_ms="首次识别战场至派发毫秒",
    ok_ms="首次识别战场至确认毫秒",
    negative="未通过的回执帧",
    retries="选向重试",
    line="派发日志行",
    receipt_line="确认日志行",
    last_line="最后回执日志行",
    located="末回执有落地证据",
    absent="末回执已离栏",
    before="末回执部署前余位",
    after="末回执部署后余位",
)
PAIR = BASE | dict(
    medic_seq="夜莺确认序号",
    mx="夜莺列",
    my="夜莺行",
    face="夜莺指令方向",
    ally_seq="队友确认序号",
    ally="队友",
    role="队友类别",
    x="队友列",
    y="队友行",
    relative_order="队友确认顺序",
    lag_ms="队友减夜莺确认毫秒",
    dx="列差",
    dy="行差",
    ahead="沿朝向格差",
    across="横向格差",
    covered="几何覆盖",
)


def _role(name):
    if name == MEDIC:
        return "医疗"
    if name in MELEE:
        return "近战"
    return "远程" if name in RANGED else "未分类"


def geometry(origin, direction, target):
    """按列右、行下旋转夜莺的矩形。输入仅为两次已确认的部署格与指令。"""
    dx, dy = target[0] - origin[0], target[1] - origin[1]
    fx, fy = VECTORS[direction]
    ahead = fx * dx + fy * dy
    across = fx * dy - fy * dx
    return dict(
        dx=dx, dy=dy, ahead=ahead, across=across, covered=-1 <= ahead <= 2 and abs(across) <= 1
    )


def _pairs(confirmed):
    for med in confirmed:
        if med["name"] != MEDIC:
            continue
        for ally in confirmed:
            if ally is med:
                continue
            m = (med["x"], med["y"])
            a = (ally["x"], ally["y"])
            yield dict(
                medic_seq=med["seq"],
                mx=m[0],
                my=m[1],
                face=med["face"],
                ally_seq=ally["seq"],
                ally=ally["name"],
                role=ally["role"],
                x=a[0],
                y=a[1],
                relative_order="早于夜莺" if ally["seq"] < med["seq"] else "晚于夜莺",
                lag_ms=ally["ok_ms"] - med["ok_ms"],
                **geometry(m, med["direction"], a),
            )


def _attempt(action, index, line, elapsed):
    name = action["operator"]
    if not isinstance(name, str) or not re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9·-]{1,20}", name):
        raise ValueError("非预期的干员名")
    x, y = action["tile"]
    if not all(type(i) is int and 0 <= i < 20 for i in (x, y)):
        raise ValueError("部署坐标不符")
    direction = action["direction"]
    return dict(
        attempt=index,
        seq=None,
        name=name,
        role=_role(name),
        x=x,
        y=y,
        face=FACES[direction],
        direction=direction,
        result="未见选向确认",
        sent_ms=elapsed,
        ok_ms=None,
        negative=0,
        retries=0,
        line=line,
    )


def review_events(events):
    """正式复验后独立遍历事件。同一次拖动的多帧回执和重试归在同一次尝试下。"""
    attempts, confirmed, accepted = [], [], []
    authorized = pending = current = start = None
    stale = stops = 0
    for line, e in enumerate(events, 1):
        k = e["event"]
        if k == "battle" and start is None:
            start = e["t_ms"]
        elif k == "authorized":
            authorized = e["action"]
        elif k == "dispatch" and e["reason"].startswith("place-"):
            if (
                start is None
                or current
                or not authorized
                or e["reason"] != "place-" + authorized["operator"]
            ):
                raise ValueError("部署派发与复核授权不一致")
            pending, authorized = authorized, None
            current = _attempt(pending, len(attempts) + 1, line, e["t_ms"] - start)
            attempts.append(current)
        elif k == "geometry" and current and e.get("aligned") is False:
            current["result"] = "选向框偏格"
        elif k == "dispatch" and e["reason"].startswith("direction-") and current:
            current["result"] = "已选向但无回执"
        elif k == "direction_retry":
            if current is None or e["action"] != pending:
                raise ValueError("选向重试未绑定到当前动作")
            current["retries"] += 1
        elif k == "receipt":
            if current is None or e["action"] != pending or type(e["ok"]) is not bool:
                raise ValueError("回执与派发不一致")
            before, after = e["before"].get("slots"), e["after"].get("slots")
            current.update(
                last_line=line,
                located=e.get("located"),
                absent=e.get("absent"),
                before=before,
                after=after,
            )
            if not e["ok"]:
                current["negative"] += 1
                current["result"] = "回执未通过"
                continue
            if not (
                current["absent"] is True
                and current["located"] is True
                and type(before) is int
                and type(after) is int
                and before == after + 1
            ):
                raise ValueError("验收证据不完整")
            current.update(
                result="确认", seq=len(confirmed) + 1, receipt_line=line, ok_ms=e["t_ms"] - start
            )
            confirmed.append(current)
            accepted.append(pending)
            current = pending = None
        elif k == "no_placement" and current:
            current["result"] = "未放置"
        elif k == "stale":
            if current is None:
                stale += 1
            elif current["result"] != "未放置":
                current["result"] = "派发后失效"
            authorized = current = pending = None
        elif k in ("input_stop", "guard_stop"):
            stops += 1
    if events[-1]["event"] != "end" or events[-1]["dispatched"] != accepted:
        raise ValueError("成功回执序列与结束记录不一致")
    failed = [a for a in attempts if a["seq"] is None]
    pairs = list(_pairs(confirmed))
    melee_pairs = [p for p in pairs if p["role"] == "近战"]
    ranged_pairs = [p for p in pairs if p["role"] == "远程"]
    covered = [p for p in melee_pairs if p["covered"]]

    def covers_both(prior_only):
        # 同一位医疗的格子需同时包含两类目标，不能把不同部署的覆盖范围拼在一起。
        by_medic = defaultdict(set)
        for pair in pairs:
            if pair["covered"] and (not prior_only or pair["ally_seq"] < pair["medic_seq"]):
                by_medic[pair["medic_seq"]].add(pair["role"])
        return int(any({"近战", "远程"} <= roles for roles in by_medic.values()))

    def first(role):
        return next((a["seq"] for a in confirmed if a["role"] == role), None)

    roles = Counter(a["role"] for a in confirmed)
    detail = dict(
        order=" → ".join(a["name"] for a in confirmed),
        path=" → ".join(f"{a['name']}({a['x']},{a['y']})朝{a['face']}" for a in confirmed),
        first_melee=first("近战"),
        first_medic=first("医疗"),
        attempts=len(attempts),
        confirmed=len(confirmed),
        unconfirmed=len(failed),
        melee=roles["近战"],
        ranged=roles["远程"],
        medic=roles["医疗"],
        unclassified=roles["未分类"],
        negative=sum(a["negative"] for a in attempts),
        recovered=sum(a["negative"] > 0 for a in confirmed),
        retries=sum(a["retries"] for a in attempts),
        stale=stale,
        stops=stops,
        no_place=sum(a["result"] == "未放置" for a in failed),
        pairs=len(pairs),
        hits=sum(p["covered"] for p in pairs),
        melee_pairs=len(melee_pairs),
        melee_hits=len(covered),
        ranged_pairs=len(ranged_pairs),
        ranged_hits=sum(p["covered"] for p in ranged_pairs),
        role_order=int([a["role"] for a in confirmed[:3]] == ["近战", "远程", "医疗"]),
        trios=int(bool(melee_pairs and ranged_pairs)),
        dual=covers_both(False),
        prior_dual=covers_both(True),
        prior_hits=sum(p["ally_seq"] < p["medic_seq"] for p in covered),
        later_hits=sum(p["ally_seq"] > p["medic_seq"] for p in covered),
        covered="、".join(p["ally"] for p in pairs if p["covered"]),
        missed="、".join(p["ally"] for p in pairs if not p["covered"]),
        faults="、".join(f"第{a['attempt']}次 {a['name']}（{a['result']}）" for a in failed),
    )
    return detail, attempts, pairs


def _aggregate(rows):
    valid = [r for r in rows if r["started"]]
    return dict(
        planned=len(rows),
        started=len(valid),
        wins=sum(r["status"] == "自主胜利" for r in valid),
        interrupted=sum(r["status"] == "中断" for r in valid),
        manual=sum(r["status"] == "接管" for r in valid),
        first_is_melee=sum(r["first_melee"] == 1 for r in valid),
        with_melee=sum(r["melee"] > 0 for r in valid),
        with_medic=sum(r["medic"] > 0 for r in valid),
        both=sum(r["melee_pairs"] > 0 for r in valid),
        with_hit=sum(r["melee_hits"] > 0 for r in valid),
        with_unconfirmed=sum(r["unconfirmed"] > 0 for r in valid),
        **{k: sum(r[k] for r in valid) for k in COUNTS},
    )


def _key(number, row):
    if (
        not re.fullmatch(r"[A-Za-z0-9-]{1,30}", row["slot"])
        or not re.fullmatch(r"\d{1,2}-\d{1,2}", row["stage"])
        or row["group"] not in tuple("ABCDEF")
    ):
        raise ValueError("试验标识不符合正式登记")
    return dict(
        round=number,
        phase=formal_stats.PHASES[row["phase"]],
        generation=row["generation"] if row["phase"] == "train" else None,
        stage=row["stage"],
        group=row["group"],
        slot=row["slot"],
        status=STATUS[row["status"]],
    )


def _audit_one(root, row):
    folder = root / "runs" / row["slot"]
    path = study._artifact(folder, "events.jsonl")
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != row["events_sha256"]:
        raise ValueError("事件在复核期间变化")
    events = [json.loads(line) for line in content.decode("utf-8-sig").splitlines()]
    detail, attempts, pairs = review_events(events)
    if detail["attempts"] != row["actions"] or detail["confirmed"] != row["confirmed"]:
        raise ValueError("部署计数与登记复验结果不一致")
    tags = {
        "execution": "执行异常",
        "interrupted": "中断",
        "last_action_unverified": "末动作未复核",
        "timeout": "观察超时",
        "latency": "推理超时",
        "model": "推理异常",
    }
    detail.update(
        issues="、".join(tags.get(k, "其他异常") for k in row["failures"]),
        events_sha256=row["events_sha256"],
    )
    return detail, attempts, pairs


def analyze(first, second):
    roots = [Path(p).resolve() for p in (first, second)]
    if roots[0] == roots[1]:
        raise ValueError("两轮不能使用同一实验目录")
    episodes, actions, relations, groups, totals = [], [], [], [], []
    sources = set()
    for number, root in enumerate(roots, 1):
        data = formal_stats.analyze(root)
        split = defaultdict(list)
        current = []
        for row in data["episodes"]:
            identity = _key(number, row)
            item = identity | dict(started=bool(row.get("started")))
            if item["started"]:
                source = row["source_sha256"]
                if source in sources:
                    raise ValueError("两轮存在共用原始录像摘要，停止汇总")
                sources.add(source)
                detail, attempts, pairs = _audit_one(root, row)
                item.update(detail)
                actions.extend(identity | a for a in attempts)
                relations.extend(identity | p for p in pairs)
            episodes.append(item)
            current.append(item)
            split[tuple(identity[k] for k in GROUP_KEYS)].append(item)
        totals.append(dict(round=number, **_aggregate(current)))
        for key, part in split.items():
            groups.append(dict(zip(GROUP_KEYS, key, strict=True)) | _aggregate(part))
    return dict(episodes=episodes, actions=actions, pairs=relations, groups=groups, totals=totals)


def _label(row):
    gen = f"第{row['generation']}代" if row["generation"] else ""
    return f"{row['round']} · {row['phase']}{gen} · {row['stage']} · {row['group']}"


def _fraction(n, d):
    return f"{n}/{d}" if d else "—"


def markdown(data):
    rows = data["episodes"]
    skipped = [r for r in rows if not r["started"]]
    failures = [r for r in rows if r.get("unconfirmed")]
    with_medic = [r for r in rows if r.get("medic")]
    lines = [
        "# 两轮正式演习的部署与医疗覆盖复核",
        "",
        f"两轮共登记 {len(rows)} 局，{len(rows) - len(skipped)} 局通过复验且已启动。"
        f"其中 {len(with_medic)} 局确认部署夜莺，{len(failures)} 局至少有一次放置未验收。"
        "以下按轮次、关卡、阶段及实验组分别统计。",
        "",
        "## 每轮概况",
        "",
        "| 轮次 | 启动/登记 | 确认/尝试 | 未验收尝试 | 曾未通过后确认 | 近战首位局 | 夜莺局 | 两者同局 | 覆盖近战局/同局 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for t in data["totals"]:
        lines.append(
            f"| {t['round']} | {t['started']}/{t['planned']} | {_fraction(t['confirmed'], t['attempts'])} "
            f"| {t['unconfirmed']} | {t['recovered']} | {t['first_is_melee']} | {t['with_medic']} "
            f"| {t['both']} | {_fraction(t['with_hit'], t['both'])} |"
        )
    lines.extend(
        [
            "",
            "首位指第一个验收成功的干员。两者同局指夜莺与至少一名近战在同一局各有成功回执。"
            "覆盖近战局要求至少一名近战的格子位于夜莺几何范围内。分母为零时用横线表示。",
            "",
            "## 分组结果",
            "",
            "| 轮次 · 阶段 · 关卡 · 组 | 启动/登记 | 自主胜局 | 近战首位局 | 确认/尝试 | 有未验收局 | 夜莺局 | 覆盖近战局/同局 | 覆盖近战对/近战对 | 两类都覆盖/三类同局 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for g in data["groups"]:
        lines.append(
            f"| {_label(g)} | {g['started']}/{g['planned']} | {g['wins']} | {g['first_is_melee']} "
            f"| {_fraction(g['confirmed'], g['attempts'])} | {g['with_unconfirmed']} | {g['with_medic']} "
            f"| {_fraction(g['with_hit'], g['both'])} | {_fraction(g['melee_hits'], g['melee_pairs'])} "
            f"| {_fraction(g['dual'], g['trios'])} |"
        )
    lines.extend(
        [
            "",
            "## 夜莺与队友的几何关系",
            "",
            "按已确认部署的格位和指令方向，右向取列差 −1 至 2、行差 −1 至 1，端点均包含。"
            "其余方向绕夜莺格心转动，列向右、行向下。每名已确认队友各配对一次，排除夜莺自身。"
            "**几何覆盖不能证明同时存活、实际朝向、实际治疗或治疗收益。** 回执先后只表示程序验收时间顺序。",
            "",
        ]
    )
    if with_medic:
        for t in data["totals"]:
            if t["with_medic"]:
                lines += [
                    f"第 {t['round']} 轮中，{t['role_order']} 局的前三次确认依次为近战、远程输出、夜莺。"
                    f"近战、远程输出和夜莺三类都有确认的共 {t['trios']} 局。"
                    f"其中 {t['dual']} 局有至少一名近战和一名远程输出的格位都在夜莺范围内，"
                    f"若只看先于夜莺确认的队友，满足条件的为 {t['prior_dual']} 局。",
                    "",
                ]
        lines.extend(
            [
                "| 轮次 · 局号 | 夜莺序号 | 范围内队友 | 范围外队友 | 覆盖近战对/近战对 | 近战先于/晚于夜莺确认且被覆盖 |",
                "|---|---:|---|---|---:|---:|",
            ]
        )
        for r in with_medic:
            lines.append(
                f"| {r['round']} · {r['slot']} | {r['first_medic']} | {r['covered'] or '—'} "
                f"| {r['missed'] or '—'} | {_fraction(r['melee_hits'], r['melee_pairs'])} "
                f"| {r['prior_hits']}/{r['later_hits']} |"
            )
    else:
        lines.append("当前没有通过验收的夜莺部署，无法估算覆盖比例。")
    lines.extend(["", "## 已派发但未验收的尝试", ""])
    if failures:
        for r in failures:
            lines.append(f"- 第 {r['round']} 轮 {r['slot']}，{r['status']}。{r['faults']}。")
    else:
        lines.append("通过复验的记录中没有未验收尝试。")
    lines.extend(
        [
            "",
            "## 逐局确认顺序",
            "",
            "| 轮次 · 局号 | 关卡 | 程序结果 | 确认/尝试 | 干员、格位与指令朝向 |",
            "|---|---|---|---:|---|",
        ]
    )
    for r in rows:
        ratio = _fraction(r["confirmed"], r["attempts"]) if r["started"] else "—"
        lines.append(
            f"| {r['round']} · {r['slot']} | {r['stage']} | {r['status']} | {ratio} | {r.get('path') or '—'} |"
        )
    lines.extend(
        [
            "",
            "## 核验范围与限制",
            "",
            "- 先按正式登记复验局票、日志、图像和结算，再独立从 events.jsonl 重建拖动与回执，核对摘要和末尾成功序列。"
            "仅按程序的原始结果分类。未完成、缺少结果、证据异常的局不进入启动样本。接管与中断保留，其结果不计自主胜利。",
            "- 每次派发放置手势计一次尝试。只接受 ok 为真的回执，还要满足落地、离栏和可部署余位减一。"
            "一次尝试的多帧观察和选向重试不另计部署。没有成功回执不能断言未落地。派发前失效和模型停止不自动算作放置故障。",
            "- 近战按两轮候选中的地面干员归类，医疗仅计夜莺。没有夜莺回执不能推断模型主动放弃医疗。"
            "两轮的关卡、候选与执行条件可能不同，组间计数用于描述，不能据此归因。",
        ]
    )
    for t in data["totals"]:
        if t["unclassified"]:
            lines.append(
                f"- 第 {t['round']} 轮有 {t['unclassified']} 次确认干员未分类，未计入近战。"
            )
    lines.extend(
        [
            "",
            "[逐局明细](episodes.csv) · [分组统计](groups.csv) · [每次放置](actions.csv) · [夜莺与队友配对](pairs.csv)",
            "",
        ]
    )
    return "\n".join(lines)


def _write(path, columns, rows):
    def value(v):
        if type(v) is bool:
            return "是" if v else "否"
        if isinstance(v, str) and v.startswith(("=", "+", "-", "@")):
            return "'" + v
        return v

    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(columns.values())
        for row in rows:
            writer.writerow([value(row.get(k)) for k in columns])


def run(first, second, out):
    out = Path(out).resolve()
    if any(out.is_relative_to(Path(root).resolve()) for root in (first, second)):
        raise ValueError("输出目录不得位于任一实验内")
    if out.exists():
        raise FileExistsError("请使用新的独立输出目录")
    data = analyze(first, second)
    doc = markdown(data)
    out.mkdir(parents=True, exist_ok=False)
    for key, columns in (
        ("episodes", EPISODE),
        ("groups", GROUP),
        ("actions", ACTION),
        ("pairs", PAIR),
    ):
        _write(out / f"{key}.csv", columns, data[key])
    (out / "support.md").write_text(doc, encoding="utf8")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    data = run(args.first, args.second, args.out)
    for t in data["totals"]:
        print(
            f"第{t['round']}轮 {t['started']}/{t['planned']} 局，确认 {t['confirmed']}/{t['attempts']}，夜莺 {t['with_medic']} 局"
        )


if __name__ == "__main__":
    main()
