"""《明日方舟》实机实验登记、进化及审计。此模块不会打开游戏或派发鼠标动作。"""

import argparse
import csv
import hashlib
import json
import random
from itertools import product
from pathlib import Path
from statistics import mean, median, quantiles

SKILLS = Path(__file__).resolve().parents[1] / "skills" / "ark"
AXES = ("P", "E")
CHOICES = {
    "P": {
        "reach": "有可见威胁时，优先覆盖威胁与防线之间未受保护的道路。",
        "support": "优先消除阻挡者的支援盲区，再扩大转角覆盖。",
        "cross": "优先覆盖两条尚有缺口的道路交会区域，避免重复已有火力。",
    },
    "E": {
        "urgent": "临近漏敌时优先支付能填补缺口的最低费用，其他时候保留阻挡费用。",
        "reserve": "已有阻挡时优先补齐可支付的远程输出，再为下一位阻挡者留费。",
        "heal": "已有阻挡且可见友方受伤时优先支付治疗费用，否则优先低费干员。",
    },
}


def _check(condition, why):
    if not condition:
        raise ValueError(why)


def _read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _json(data):
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def _digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _lock(path, data):
    """写一次。只有汇总报表允许重建。"""
    with path.open("x", encoding="utf-8", newline="\n") as f:
        f.write(_json({"data": data, "sha256": _digest(_json(data))}))


def _unlock(path):
    doc = _read(path)
    _check(_digest(_json(doc["data"])) == doc["sha256"], f"{path} 登记摘要不符")
    return doc["data"]


def initialize(
    root, train, transfer, holdout, model="deepseek-flash", seed=2026, *, backend="windows"
):
    """生成 6 个课程槽位、16 个训练槽位和 6 个留出槽位，不建立任何对局数据。"""
    root = Path(root)
    stages = [s.strip() for s in (train, transfer, holdout)]
    _check(all(stages) and len(set(x.casefold() for x in stages)) == 3, "请使用三个不同关卡")
    _check(model.strip(), "需指定模型")
    _check(backend in ("windows", "adb"), "实验后端未登记")
    rng = random.Random(seed)
    slots = {}

    def add(name, phase, stage, group, generation=0, pair=None, axis=None):
        slots[name] = dict(
            phase=phase, stage=stage, group=group, generation=generation, pair=pair, axis=axis
        )

    for phase, stage, groups in [("base", stages[0], "ABCD"), ("transfer", stages[1], "CD")]:
        for group in groups:
            add(f"{phase}-{group}", phase, stage, group)
    for gen in (1, 2):
        # E 组两次 P1/E1 为不同实战局，各自只计入一个轴的排名。
        trials = [
            (f"E{gen}-{a}{i}", "E", [i, None] if a == "P" else [None, i], a)
            for a, i in product(AXES, range(2))
        ]
        trials += [(f"F{gen}-{i}{j}", "F", [i, j], None) for i, j in product(range(2), repeat=2)]
        rng.shuffle(trials)
        for name, group, pair, axis in trials:
            add(name, "train", stages[0], group, gen, pair, axis)
    tests = list(product(("E", "F"), (1, 2, 3)))
    rng.shuffle(tests)
    for group, rep in tests:
        add(f"test-{group}{rep}", "test", stages[2], group, 2)
    pop = {
        k: (SKILLS / k / "SKILL.md").read_text(encoding="utf-8") for k in ("P1", "P2", "E1", "E2")
    }
    root.mkdir(parents=True, exist_ok=False)
    plan = dict(model=model, seed=seed, slots=slots, skills=pop)
    if backend == "adb":
        plan["backend"] = "adb"
    _lock(root / "study.json", plan)
    (root / "runs").mkdir()
    return report(root)


def _ticket(root, doc, slot):
    _check(slot in doc["slots"], "未登记的实验槽位")
    spec = doc["slots"][slot]
    group = spec["group"]
    info = {k: spec[k] for k in ("group", "phase", "stage", "generation")}
    out = dict(slot=slot, **info, model=doc["model"])
    ids = [None, None]
    pop = doc["skills"].copy()
    if group == "D":
        ids = ["P1", "E1"]
    elif spec["phase"] == "test":
        for key in ("E", "F"):
            frozen = _unlock(root / (key + "-frozen.json"))
            _check(frozen == _freeze_data(root, doc, key), "训练数据或冻结记录已改变")
            if key == group:
                ids = frozen["winners"]
                pop.update(frozen["skills"])
    elif spec["phase"] == "train":
        candidates = {"P": ["P1", "P2"], "E": ["E1", "E2"]}
        if spec["generation"] == 2:
            change = _unlock(root / (group + "-next.json"))
            _check(change["scores"] == _scores(root, doc, group, 1), "首代结果已改变")
            candidates = change["candidates"]
            pop.update(change["children"])
        ids = [
            axis + "1" if idx is None else candidates[axis][idx]
            for axis, idx in zip(AXES, spec["pair"], strict=True)
        ]
    for prefix, key in zip(("p", "e"), ids, strict=True):
        out[prefix + "_id"] = key
        out[prefix + "_text"] = pop.get(key, "")
        out[prefix + "_hash"] = _digest(pop[key]) if key else None
    return out


def ticket(root, slot):
    """只给出此局的版本、模型、分组和策略正文，尚未完成的上一代不得提前进入下一代。"""
    root = Path(root)
    return _ticket(root, _unlock(root / "study.json"), slot)


def _artifact(folder, name, suffix=None):
    _check(isinstance(name, str) and name and not Path(name).is_absolute(), "证据必须使用相对路径")
    path = (folder / name).resolve()
    _check(
        path.is_relative_to(folder.resolve()) and path.is_file() and path.stat().st_size,
        f"证据不在局内或为空 {name}",
    )
    if suffix:
        _check(path.suffix.lower() == suffix, f"证据格式错误 {name}")
    return path


def _same_settings(older, current, same_stage):
    keys = ["model", "max_calls", "max_seconds", "max_age_ms", "model_timeout", "max_recovery"]
    if same_stage:
        keys.extend(["profile_sha256", "reference_sha256", "calibration", "drag_px"])
    if "Android input" in (older.get("transport"), current.get("transport")):
        exclude = set() if same_stage else {"profile_sha256", "calibration", "profile"}
        keys = sorted((older.keys() | current.keys()) - exclude)
    for key in keys:
        _check(older.get(key) == current.get(key), f"实验条件改变 {key}")


def check_settings(root, slot, settings):
    """启动前只比较登记的配置参数，不读取其他关的表现或动作。"""
    root = Path(root)
    doc = _unlock(root / "study.json")
    _check(slot in doc["slots"] and settings["model"] == doc["model"], "未登记的局号或模型")
    for key, spec in doc["slots"].items():
        p = root / "runs" / key / "settings.json"
        if key != slot and p.is_file():
            _same_settings(_read(p), settings, spec["stage"] == doc["slots"][slot]["stage"])


def _row(root, doc, slot):
    folder = root / "runs" / slot
    expected = _ticket(root, doc, slot)
    if doc.get("backend") == "adb":
        from .adb_study import checked_row

        cache = doc.setdefault("_adb_rows", {})
        if slot not in cache:
            cache[slot] = checked_row(folder, expected)
        return cache[slot]
    row = _read(folder / "result.json")
    for k, v in expected.items():
        if not k.endswith("_text"):
            _check(k in row and row[k] == v, f"{slot} 的 {k} 不匹配")
    _check(row["run_id"] == slot and row["mode"] == "ark-live", f"{slot} 非实机或局号错误")
    for k in ("started", "manual", "first_deploy_ok"):
        _check(type(row[k]) is bool, f"{slot} 的 {k} 应为布尔值")
    for k in ("invalid", "calls", "cost_micro_cny", "duration_ms", "actions", "confirmed"):
        _check(type(row[k]) is int and row[k] >= 0, f"{slot} 的 {k} 无效")
    _check(row["confirmed"] <= row["actions"], "确认数大于操作数")
    _check(
        isinstance(row["failures"], list) and all(isinstance(x, str) for x in row["failures"]),
        "失败原因应为字符串列表",
    )
    _check(row["outcome"] in ("win", "loss", "interrupted"), "未知结算")
    for k, total in (("life", "max_life"), ("kills", "total_enemies")):
        n, d = row[k], row[total]
        _check(d is None or type(d) is int and d > 0, f"{slot} 的 {total} 无效")
        _check(
            n is None or type(n) is int and n >= 0 and (d is None or n <= d), f"{slot} 的 {k} 越界"
        )
    if row["outcome"] != "interrupted":
        _check(row["started"], "未启动却有结算")
        for name in ("video", "events", "settlement"):
            _artifact(folder, row[name])
    if row["started"]:
        _check(_read(_artifact(folder, "ticket.json")) == expected, "实战 Skill 快照不符")
        config = _read(_artifact(folder, "settings.json"))
        _check(config["model"] == doc["model"], "实战模型与计划不符")
        _check(row["calls"] <= config["max_calls"], "调用数超出登记上限")
        row["settings_sha256"] = _digest(_json(config))
    return row


def _ratio(rows, numerator, denominator):
    if not rows or any(r[numerator] is None or r[denominator] is None for r in rows):
        return None
    return mean(r[numerator] / r[denominator] for r in rows)


def _scores(root, doc, group, generation):
    _check(group in ("E", "F") and generation in (1, 2), "只能对 E/F 训练局排名")
    # 每次公开调用重新加载 study.json，缓存只在同一轮递归核对中复用。
    cache = doc.setdefault("_checked_scores", {})
    if (group, generation) in cache:
        return cache[group, generation]
    rows = {}
    for name, spec in doc["slots"].items():
        if (spec["group"], spec["phase"], spec["generation"]) == (group, "train", generation):
            result = _row(root, doc, name)
            _check(result["started"], f"{name} 未启动，无法排名")
            rows[name] = result
    _check(len(rows) == 4, "必须完成同代四个槽位")
    if doc.get("backend") == "adb":
        _check(len({r["source_sha256"] for r in rows.values()}) == len(rows), "同代实机录像重复")
    configs = [_read(root / "runs" / name / "settings.json") for name in rows]
    for config in configs[1:]:
        _same_settings(configs[0], config, True)
    scores = {}
    for axis in AXES:
        field = axis.lower() + "_id"
        # E 组固定搭档不会成为计分对象。F 组每个个体恰有两位搭档。
        own = [r for s, r in rows.items() if doc["slots"][s]["axis"] in (axis, None)]
        ids = sorted({r[field] for r in own})
        _check(len(ids) == 2, "需要两个不同候选")
        for key in ids:
            trials = [r for r in own if r[field] == key]
            _check(len(trials) == (1 if group == "E" else 2), "候选搭档数不等")
            wins = [r for r in trials if r["outcome"] == "win" and not r["manual"]]
            losses = [r for r in trials if r["outcome"] == "loss" and not r["manual"]]
            scores[key] = dict(
                runs=[r["run_id"] for r in trials],
                win_rate=len(wins) / len(trials),
                life_ratio=_ratio(wins, "life", "max_life"),
                kill_ratio=_ratio(losses, "kills", "total_enemies"),
                invalid=sum(r["invalid"] for r in trials),
            )
        metrics = [
            k
            for k in ("win_rate", "life_ratio", "kill_ratio")
            if all(scores[j][k] is not None for j in ids)
        ]
        # 计分完全相同时保留父代。首次筛选平手保留编号较小者。
        parent = (
            ids[0]
            if generation == 1
            else _unlock(root / (group + "-next.json"))["candidates"][axis][0]
        )
        for key in ids:
            s = scores[key]
            s["key"] = [s[k] for k in metrics] + [-s["invalid"]]
        ids.sort(key=lambda k: (scores[k]["key"], k == parent), reverse=True)
        tied = scores[ids[0]]["key"] == scores[ids[1]]["key"]
        for i, k in enumerate(ids):
            scores[k].update(place=i + 1, tied=tied, metrics=metrics + ["-invalid"])
    cache[group, generation] = dict(rows_sha256=_digest(_json(rows)), candidates=scores)
    return cache[group, generation]


def rank(root, group, generation):
    root = Path(root)
    return _scores(root, _unlock(root / "study.json"), group, generation)


def _top(scores, axis):
    return next(
        k for k, v in scores["candidates"].items() if k.startswith(axis) and v["place"] == 1
    )


def _context(root, doc, axis, slot, frame, reason):
    _check(axis in AXES and slot in doc["slots"], "需已登记的角色与局号")
    spec = doc["slots"][slot]
    _check(
        spec["phase"] == "train" and spec["generation"] == 1 and spec["axis"] in (axis, None),
        "变异只可引用当前角色首代训练记录",
    )
    row = _row(root, doc, slot)
    _check(
        row["started"] and not row["manual"] and row["outcome"] != "interrupted",
        "接管和中断不作变异依据",
    )
    _check(
        row["outcome"] == "loss"
        or row["life"] is not None
        and row["max_life"]
        and row["life"] < row["max_life"],
        "需要失败或实际漏敌证据",
    )
    _check(
        not {"vision", "execution", "timeout", "latency", "last_action_unverified"}.intersection(
            row["failures"]
        ),
        "视觉、执行、延迟故障不能直接归因于策略",
    )
    _check(isinstance(reason, str) and 1 <= len(reason.strip()) <= 200, "请说明观察到的策略失误")
    folder = root / "runs" / slot
    image = _artifact(folder, frame, ".png")
    adb = doc.get("backend") == "adb"
    if adb:
        _check(
            "model" not in row["failures"] and row["unknown_usage"] == 0,
            "模型请求不完整，不能归因于策略",
        )
        _check(image.parent == folder.resolve() and image.name == frame, "仅接受本局决策原图")
    else:
        _check(image.is_relative_to((folder / "frames").resolve()), "片段应取自本局 frames")
    digest = hashlib.sha256(image.read_bytes()).hexdigest()
    examples = [
        e
        for e in _timeline(_artifact(folder, row["events"]))
        if e["event"] == "proposal"
        and e.get("input_image") == frame
        and e.get("board", {}).get("frame_sha256") == digest
        and e.get("trace", {}).get("image_sha256") == digest
        and e.get("trace", {}).get("calls", 0) > 0
    ]
    if adb:
        # ADB 逐帧记录已经过 _row 的 observation → decision 校验。
        examples = [
            dict(frame_id=e["trace"]["frame_id"], t_ms=e["t_ms"])
            for e in _timeline(_artifact(folder, row["events"]))
            if e["event"] == "decision"
            and e["image"] == frame
            and e["trace"].get("image_sha256") == digest
            and e["trace"]["calls"] > 0
        ]
    _check(len(examples) == 1, "只可使用本局实际提交给模型、摘要相同的输入截图")
    parent = _top(_scores(root, doc, row["group"], 1), axis)
    context = dict(
        model=doc["model"],
        group=row["group"],
        axis=axis,
        parent=parent,
        skill=doc["skills"][parent],
        slot=slot,
        observed_skill=row[axis.lower() + "_id"],
        frame=frame,
        frame_sha256=digest,
        frame_id=examples[0]["frame_id"],
        t_ms=examples[0]["t_ms"],
        outcome=row["outcome"],
        life=row["life"],
        kills=row["kills"],
        finding=reason,
        options=CHOICES[axis],
        instruction="只替换父版本的一条排序规则。选择 options 中一个键，给出预期影响和可核验原因。不得新增字段。",
        schema={"choice": "选项键", "prediction": "预期影响", "reason": "可见依据"},
    )
    return image, context


def propose(root, axis, slot, frame, reason, target, ask_model=False, key_file=None):
    root = Path(root)
    doc = _unlock(root / "study.json")
    _check(not Path(target).exists(), "已存在建议文件")
    image, context = _context(root, doc, axis, slot, frame, reason)
    result = dict(context=context, answer=None, usage=None)
    if ask_model:
        from .brain import request_revision
        from .cloud import client_for

        _check(doc["model"] == "deepseek-flash", "只允许按协议使用同一模型")
        result["answer"], result["usage"] = request_revision(
            client_for(key_file, 12), image, context
        )
    with Path(target).open("x", encoding="utf-8") as f:
        f.write(_json(result))
    return result


def _child(root, doc, group, axis, proposal):
    ctx = proposal["context"]
    _, expected = _context(root, doc, axis, ctx["slot"], ctx["frame"], ctx["finding"])
    _check(ctx == expected and ctx["group"] == group, "模型请求与本组训练证据不符")
    ans, usage = proposal["answer"], proposal["usage"]
    _check(
        isinstance(usage, dict)
        and usage.get("model") == doc["model"]
        and all(
            type(usage.get(k)) is int and usage[k] >= 0
            for k in ("prompt_tokens", "completion_tokens", "cost_micro_cny", "elapsed_ms")
        )
        and usage["prompt_tokens"] > 0
        and usage["cost_micro_cny"] == 2 * usage["prompt_tokens"] + 8 * usage["completion_tokens"],
        "缺少与模型、令牌及费用匹配的回执",
    )
    _check(
        isinstance(ans, dict)
        and set(ans) == {"choice", "reason", "prediction"}
        and all(isinstance(v, str) and 0 < len(v.strip()) <= 400 for v in ans.values()),
        "变异必须只选择一条排序规则，附原因和预期影响",
    )
    _check(ans["choice"] in CHOICES[axis], "排序选择超出限定范围")
    parent = ctx["parent"]
    text = doc["skills"][parent]
    lines = [s for s in text.splitlines() if s.startswith("- 排序　")]
    _check(len(lines) == 1, "父规则缺少唯一排序行")
    child = axis + "3-" + group
    new = text.replace(lines[0], "- 排序　" + CHOICES[axis][ans["choice"]])
    new = new.replace("name: arknights-" + parent.lower(), "name: arknights-" + child.lower())
    return child, new


def advance(root, group, *, reviewer, spatial=None, resource=None):
    """仅导入已复核的响应。不提交某轴的变异时显式保留两个首代版本。"""
    root = Path(root)
    doc = _unlock(root / "study.json")
    scores = _scores(root, doc, group, 1)
    _check(reviewer.strip(), "请登记实际复核人")
    result = dict(scores=scores, reviewer=reviewer, children={}, candidates={}, proposals={})
    for axis, proposal in zip(AXES, (spatial, resource), strict=True):
        parent = _top(scores, axis)
        other = next(k for k in doc["skills"] if k.startswith(axis) and k != parent)
        if proposal is not None:
            other, text = _child(root, doc, group, axis, proposal)
            result["children"][other] = text
            result["proposals"][axis] = proposal
        result["candidates"][axis] = [parent, other]
    _lock(root / (group + "-next.json"), result)
    return result


def _freeze_data(root, doc, group):
    scores = _scores(root, doc, group, 2)
    winners = [_top(scores, axis) for axis in AXES]
    change = _unlock(root / (group + "-next.json"))
    all_skills = doc["skills"] | change["children"]
    return dict(
        winners=winners,
        scores=scores,
        skills={k: all_skills[k] for k in winners},
        hashes={k: _digest(all_skills[k]) for k in winners},
    )


def freeze(root, group):
    root = Path(root)
    data = _freeze_data(root, _unlock(root / "study.json"), group)
    _lock(root / (group + "-frozen.json"), data)
    return data


def summarize(rows):
    """实战完成率要求无接管，未启动、接管、故障分别记录，缺失比率保留为 null。"""
    started = [r for r in rows if r["started"]]
    complete = [r for r in started if not r["manual"] and r["outcome"] in ("win", "loss")]
    wins = [r for r in complete if r["outcome"] == "win"]
    losses = [r for r in complete if r["outcome"] == "loss"]
    n = len(started)
    times = [r["duration_ms"] for r in started]
    first = sum(r["first_deploy_ok"] for r in started)
    return dict(
        started=n,
        wins=len(wins),
        win_rate=len(wins) / n if n else None,
        completed=len(complete),
        completion_rate=len(complete) / n if n else None,
        first_deploy_ok=first,
        first_deploy_rate=first / n if n else None,
        preflight_failed=len(rows) - n,
        manual=sum(r["manual"] for r in started),
        interrupted=sum(r["outcome"] == "interrupted" for r in started),
        invalid=sum(r["invalid"] for r in started),
        life_ratio=_ratio(wins, "life", "max_life"),
        kill_ratio=_ratio(losses, "kills", "total_enemies"),
        mean_calls=mean(r["calls"] for r in started) if n else None,
        duration_mean_ms=mean(times) if times else None,
        duration_p50_ms=median(times) if times else None,
        duration_p95_ms=quantiles(times, n=100, method="inclusive")[94]
        if n > 1
        else times[0]
        if times
        else None,
        cost_micro_cny=sum(r["cost_micro_cny"] for r in started),
    )


def _csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        table = csv.DictWriter(f, fieldnames=list(rows[0]))
        table.writeheader()
        for row in rows:
            # 防止将从客户端读出的自由文本交给电子表格作公式。
            table.writerow(
                {
                    k: (
                        "'" + v
                        if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@"))
                        else v
                    )
                    for k, v in row.items()
                }
            )


def report(root):
    root = Path(root)
    doc = _unlock(root / "study.json")
    known = set(doc["slots"])
    paths = {p.parent.name for p in (root / "runs").glob("*/result.json")}
    _check(paths <= known, "发现未登记或重复复制的局号")
    rows = []
    settings_by_stage = {}
    adb = doc.get("backend") == "adb"
    media = {}
    schedule = []
    for slot, s in doc["slots"].items():
        state = "pending"
        p_id = e_id = None
        if slot in paths:
            row = _row(root, doc, slot)
            if adb:
                from .adb_study import media_status

                media[slot] = media_status(root / "runs" / slot, row)
            if row["started"]:
                stage = s["stage"]
                config = _read(root / "runs" / slot / "settings.json")
                for previous, old in settings_by_stage.items():
                    _same_settings(old, config, stage == previous)
                settings_by_stage[stage] = config
            rows.append(row)
            p_id, e_id = row["p_id"], row["e_id"]
            state = (
                "not-started"
                if not row["started"]
                else "manual"
                if row["manual"]
                else row["outcome"]
            )
        elif (root / "runs" / slot).exists():
            state = "incomplete-folder"
        else:
            waiting = (
                s["phase"] == "test"
                and not all((root / (g + "-frozen.json")).is_file() for g in ("E", "F"))
                or s["phase"] == "train"
                and s["generation"] == 2
                and not (root / (s["group"] + "-next.json")).is_file()
            )
            if waiting:
                state = "locked"
            else:
                current = _ticket(root, doc, slot)
                p_id, e_id = current["p_id"], current["e_id"]
        schedule.append(
            dict(
                slot=slot,
                stage=s["stage"],
                phase=s["phase"],
                group=s["group"],
                generation=s["generation"],
                axis=s["axis"],
                p_id=p_id,
                e_id=e_id,
                candidates=json.dumps(s["pair"]),
                status=state,
            )
        )
    _csv(root / "schedule.csv", schedule)
    if adb:
        _check(len({r["source_sha256"] for r in rows}) == len(rows), "ADB 实机录像重复")
    missing = [
        r["slot"]
        for r in schedule
        if r["status"] in ("pending", "locked", "incomplete-folder", "not-started")
    ]
    groups = []
    for key in dict.fromkeys((r["phase"], r["stage"], r["group"], r["generation"]) for r in rows):
        phase, stage, group, gen = key
        part = [r for r in rows if (r["phase"], r["stage"], r["group"], r["generation"]) == key]
        groups.append(
            dict(phase=phase, stage=stage, group=group, generation=gen, **summarize(part))
        )
    answer = dict(
        planned=28, started=sum(r["started"] for r in rows), missing=missing, groups=groups
    )
    if adb:
        answer.update(
            backend="adb",
            media=media,
            pending_video=[k for k, v in media.items() if v == "pending"],
        )
    if rows:
        _csv(root / "groups.csv", groups)
        fields = (
            "slot",
            "phase",
            "stage",
            "group",
            "generation",
            "p_id",
            "e_id",
            "p_hash",
            "e_hash",
            "model",
            "settings_sha256",
            "started",
            "manual",
            "outcome",
            "life",
            "max_life",
            "kills",
            "total_enemies",
            "first_deploy_ok",
            "calls",
            "actions",
            "confirmed",
            "invalid",
            "duration_ms",
            "cost_micro_cny",
            "failures",
            "video",
            "events",
            "settlement",
        )
        _csv(
            root / "episodes.csv",
            [
                {k: r.get(k) if k != "failures" else ", ".join(r[k]) for k in fields}
                | (
                    dict(
                        stars=r["stars"],
                        source_sha256=r["source_sha256"],
                        events_sha256=r["events_sha256"],
                        video_status=media[r["slot"]],
                        unknown_usage=r["unknown_usage"],
                        hud_sources=json.dumps(r["hud_sources"]),
                    )
                    if adb
                    else {}
                )
                for r in rows
            ],
        )
        (root / "report.json").write_text(_json(answer), encoding="utf-8")
        md = [
            "# 明日方舟实机实验",
            "",
            f"计划 28 局，已启动 {answer['started']} 局。未启动的槽位请查 schedule.csv。",
            "",
            "|阶段|关卡|组|代|自主胜利|完整结算|首次部署|平均调用|平均时长（秒）|调用费用（元）|",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        for g in groups:
            n = g["started"]
            avg = f"{g['mean_calls']:.1f}" if n else "—"
            secs = f"{g['duration_mean_ms'] / 1000:.1f}" if n else "—"
            frac = [f"{g[k]}/{n}" if n else "—" for k in ("wins", "completed", "first_deploy_ok")]
            md.append(
                "|"
                + "|".join(
                    map(
                        str,
                        [
                            g["phase"],
                            g["stage"],
                            g["group"],
                            g["generation"],
                            *frac,
                            avg,
                            secs,
                            g["cost_micro_cny"] / 1_000_000,
                        ],
                    )
                )
                + "|"
            )
        md.extend(
            [
                "",
                "自主胜局、完整结算均排除人工接管。启动后中断仍计入分母。"
                "各代训练仅用于筛选版本，不能并入留出对照。"
                "费用为本局回执确认金额，局间变异调用单独记录在版本文件中。",
                "",
                "A 与 B 比较反馈，C 与 D 比较空间和费用规则。"
                "E 与 F 只在两代等预算训练、冻结并完成留出测试后比较。样本有限，报告原始分数。",
                "",
                "每局的录像、事件、失败分类及结算图相对路径见 episodes.csv。",
            ]
        )
        if adb:
            md.extend(
                [
                    "",
                    "Android 端使用 ADB 截图与触控，原始录屏摘要随每局结果登记。"
                    "耐久和击杀取最后一次可见的读数，可能早于结算。"
                    f"尚有 {len(answer['pending_video'])} 局等待转码。录像就绪后使用 verify-media 独立核验。",
                ]
            )
        (root / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return answer


def _timeline(path):
    events = []
    last = 0
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            row = json.loads(line)
            tick = row["t_ms"]
            _check(type(tick) in (float, int) and tick >= last, f"{path.name} 时间倒退或无效")
            events.append(row)
            last = tick
    _check(events, f"{path.name} 为空")
    return events


def _gestures(folder, required):
    path = folder / "pointer.jsonl"
    if not path.exists() and not required:
        return dict(drags=0, taps=0, cancelled=0)
    trace = _timeline(_artifact(folder, "pointer.jsonl"))
    totals = dict(drags=0, taps=0, cancelled=0)
    current = None
    moving = approved = False
    for step in trace:
        phase = step["phase"]
        if phase == "down":
            _check(current is None, "前一次按下未结束")
            current = step["gesture"]
            moving = approved = False
            continue
        _check(current is not None and current == step["gesture"], "手势编号错误")
        if phase == "move":
            _check(not approved, "已批准松手后不应继续移动")
            moving = True
        elif phase == "verify":
            _check(moving and not approved, "拖动中间检查顺序错误")
            approved = step["accepted"] is True
        elif phase in ("up", "cancel"):
            _check(phase == "cancel" or not moving or approved, "拖动未通过检查即松开")
            key = "cancelled" if phase == "cancel" else "drags" if moving else "taps"
            totals[key] += 1
            current = None
        else:
            raise ValueError("未知鼠标事件")
    _check(current is None, "最后一个手势未结束")
    return totals


def _audit_actions(folder, events, row):
    """追溯已确认的部署到原始输入和再授权帧。A 组复用开局计划，不算二次推理。"""
    frames, proposals, approved, actions = {}, {}, {}, {}
    chain = []
    for e in events:
        kind = e["event"]
        if kind == "frame":
            frames[e["frame_id"]] = e
        elif kind == "proposal":
            key = e["frame_id"]
            trace = e["trace"]
            _check(
                key in frames and key not in proposals and trace["frame_id"] == key,
                "提案与截图不匹配",
            )
            if trace["calls"]:
                png = _artifact(folder, e["input_image"], ".png")
                digest = hashlib.sha256(png.read_bytes()).hexdigest()
                _check(
                    digest == trace["image_sha256"] == e["board"]["frame_sha256"],
                    "模型输入摘要不符",
                )
            proposals[key] = e
        elif kind == "authorized":
            source, fresh = e["proposal"], e["fresh_frame"]
            _check(source in proposals and fresh in frames and fresh > source, "授权缺少复读帧")
            approved[fresh] = proposals[source]
        elif kind == "action":
            action = e["payload"]
            key = action["action_id"]
            fresh = action["frame_id"]
            _check(key not in actions and fresh in approved, "动作重复或未经复核")
            plan = approved.pop(fresh)
            _check(
                all(plan["action"][k] == action[k] for k in ("operator", "tile", "direction")),
                "动作与提案不一致",
            )
            actions[key] = dict(
                action_id=key,
                model_frame=plan["frame_id"],
                fresh_frame=fresh,
                calls=plan["trace"]["calls"],
                input_sha256=plan["board"]["frame_sha256"],
            )
        elif kind == "receipt" and e["result"]["status"] == "confirmed":
            action = actions.pop(e["action_id"], None)
            after = e["after_frame"]
            _check(
                action is not None and after in frames and after > action["fresh_frame"],
                "部署回执重复或缺少反馈图",
            )
            action.update(after_frame=after, t_ms=e["t_ms"])
            chain.append(action)
    _check(len(chain) == row["confirmed"], "确认次数与结算记录不符")
    linked = any(
        a["calls"]
        and b["calls"]
        and b["model_frame"] > a["after_frame"]
        and a["input_sha256"] != b["input_sha256"]
        for a, b in zip(chain, chain[1:], strict=False)
    )
    return dict(confirmed_trace=chain, new_image_replanned=linked)


def verify_media(root, slot):
    """解码录像与决策原图，复算恒定帧率的保持时隙并复查手势。不能代替人工核定胜负。"""
    import cv2
    import numpy as np

    root = Path(root)
    doc = _unlock(root / "study.json")
    if doc.get("backend") == "adb":
        from .adb_study import verify_adb_media

        return verify_adb_media(root / "runs" / slot, _ticket(root, doc, slot))
    row = _row(root, doc, slot)
    folder = root / "runs" / slot
    device = _read(_artifact(folder, "device.json"))
    size = tuple(device["size"])
    fps = device["fps"]
    _check(len(size) == 2 and fps > 0, "录像尺寸或帧率无效")
    video = _artifact(folder, row["video"], ".avi")
    samples = _timeline(_artifact(folder, "video.jsonl"))
    _check(not any("error" in s for s in samples), "录像采集线程有错误")
    first = last = samples[0]["capture_end_ms"]
    slot_index = -1
    kept = 0
    gaps = []
    for i, s in enumerate(samples, 1):
        t = s["capture_end_ms"]
        idx = round((t - first) * fps / 1000)
        _check(
            s["sample"] == i and last <= t and 0 <= s["capture_start_ms"] <= t <= s["t_ms"],
            "录像采样顺序错误",
        )
        _check(
            s["video_frame"] == idx
            and s["inserted"] is (idx > slot_index)
            and s["video_ms"] == idx * 1000 // fps,
            "录像索引与采样时间不符",
        )
        kept += int(s["inserted"])
        gaps.append(t - last)
        slot_index, last = idx, t
    cap = cv2.VideoCapture(str(video))
    count = 0
    try:
        _check(
            cap.isOpened() and abs(cap.get(cv2.CAP_PROP_FPS) - fps) < 0.01, "录像无法打开或帧率不符"
        )
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            _check(frame.shape[1::-1] == size, "录像与设备尺寸不符")
            count += 1
    finally:
        cap.release()
    _check(count == slot_index + 1, "录像尾帧或总帧数与时间线不符")
    if (folder / "video_summary.json").is_file():
        info = _read(folder / "video_summary.json")
        _check(
            info["samples"] == len(samples)
            and info["encoded_frames"] == count
            and info["checked_endpoints"]
            and not info["capture_error"],
            "录像小结不一致或采集异常",
        )
    events = _timeline(_artifact(folder, row["events"]))
    seen = set()
    images = set()
    end_frame = None
    for e in events:
        if e["event"] != "frame":
            continue
        _check(e["frame_id"] not in seen, "重复的画面编号")
        seen.add(e["frame_id"])
        end_frame = _artifact(folder, e["image"], ".png")
        png = end_frame.read_bytes()
        digest = hashlib.sha256(png).hexdigest()
        _check(digest == e["sha256"], "决策原图摘要不符")
        img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
        _check(img is not None and img.shape[1::-1] == size, "决策画面分辨率与设备信息不符")
        images.add(digest)
    _check(seen, "事件中没有原始画面")
    if row["settlement"] is not None:
        _check(
            end_frame == _artifact(folder, row["settlement"], ".png"), "结算图未对齐最后的观察帧"
        )
    return dict(
        slot=slot,
        frames=count,
        fps=fps,
        resolution=size,
        recorded_samples=len(samples),
        inserted=kept,
        held_video_frames=count - kept,
        max_sample_gap_ms=max(gaps),
        observed_frames=len(seen),
        distinct_images=len(images),
        settlement=row["settlement"],
        **_audit_actions(folder, events, row),
        **_gestures(folder, row["outcome"] != "interrupted"),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="cmd", required=True)
    p = cmds.add_parser("init")
    p.add_argument("root", type=Path)
    for name in ("train", "transfer", "holdout"):
        p.add_argument("--" + name, required=True)
    p.add_argument("--model", default="deepseek-flash")
    p.add_argument("--seed", type=int, default=2026)
    p.add_argument("--backend", choices=("windows", "adb"), default="windows")
    for cmd in ("list", "report", "rank", "advance", "freeze", "propose", "verify-media"):
        p = cmds.add_parser(cmd)
        p.add_argument("root", type=Path)
        if cmd == "verify-media":
            p.add_argument("slot")
        if cmd in ("rank", "advance", "freeze"):
            p.add_argument("group", choices=["E", "F"])
        if cmd == "rank":
            p.add_argument("generation", type=int, choices=[1, 2])
        if cmd == "advance":
            p.add_argument("--reviewer", required=True)
            p.add_argument("--spatial", type=Path)
            p.add_argument("--resource", type=Path)
        if cmd == "propose":
            p.add_argument("axis", choices=AXES)
            p.add_argument("slot")
            p.add_argument("frame")
            p.add_argument("--key-file", type=Path, help="仅在 --ask-model 时使用指定本地凭据文件")
            p.add_argument("--reason", required=True)
            p.add_argument("--out", type=Path, required=True)
            p.add_argument(
                "--ask-model", action="store_true", help="将限定的截图发给 DeepSeek，可能计费"
            )
    a = parser.parse_args()
    if a.cmd == "init":
        result = initialize(
            a.root, a.train, a.transfer, a.holdout, a.model, a.seed, backend=a.backend
        )
    elif a.cmd == "list":
        report(a.root)
        print((a.root / "schedule.csv").read_text(encoding="utf-8-sig"))
        return
    elif a.cmd == "rank":
        result = rank(a.root, a.group, a.generation)
    elif a.cmd == "advance":
        result = advance(
            a.root,
            a.group,
            reviewer=a.reviewer,
            spatial=_read(a.spatial) if a.spatial else None,
            resource=_read(a.resource) if a.resource else None,
        )
    elif a.cmd == "freeze":
        result = freeze(a.root, a.group)
    elif a.cmd == "propose":
        result = propose(a.root, a.axis, a.slot, a.frame, a.reason, a.out, a.ask_model, a.key_file)
    elif a.cmd == "verify-media":
        result = verify_media(a.root, a.slot)
    else:
        result = report(a.root)
    print(_json(result))


if __name__ == "__main__":
    from agents.deepseek_client import APIError

    try:
        main()
    except (OSError, ValueError, KeyError, APIError) as exc:
        raise SystemExit(f"实验登记或复核失败，未启动游戏。{exc}") from None
