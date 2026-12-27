"""Retrospective coverage audit for six 3-1 practices. No device or model calls."""

import argparse
import csv
import json
from pathlib import Path

from . import field_guide, lane_trial, round2_maps, study
from .pilot import must
from .transfer_report import sha

ROOT = Path("runs/coverage/three-lanes")
STAGE = "3-1"
# Compare the same fixed reference tiles in both cohorts, including empty tiles.
FRONT = frozenset({(6, 2), (7, 3), (7, 4)})


def road_cells(field):
    """Only count actual ground, never a high tile or the goal in the same row."""
    grid = round2_maps.TERRAIN[STAGE]
    rows = {y for _, y in round2_maps.MAPS[STAGE][1]}
    return sorted(
        (x, y) for x, y in field if y in rows and 0 <= x < len(grid[y]) and grid[y][x] == "."
    )


def zone(receipt):
    action = receipt["action"]
    return field_guide.footprint((*action["tile"], action["direction"]), action["operator"])


def extract(root):
    result = study._read(root / "result.json")
    log = root / "events.jsonl"
    must(result["events_sha256"] == sha(log) and result["stage"] == STAGE, "局面绑定错误")
    events = study._timeline(log)
    start = next(e["t_ms"] for e in events if e["event"] == "battle")
    actions = [e for e in events if e["event"] == "receipt" and e["ok"]]
    must(len(actions) == result["confirmed"], "回执数与结果不一致")
    archers = [r for r in actions if r["action"]["operator"] in lane_trial.ARCHERS]
    medics = [r for r in actions if r["action"]["operator"] == "夜莺"]
    must(archers and medics, "本组比较需要狙击与医疗的回执")
    first = archers[0]
    medic = medics[0]
    cells = road_cells(zone(first))
    pre = [a["action"] for a in actions if a["t_ms"] < medic["t_ms"]]

    def at(e):
        act = e["action"]
        return act["operator"] + str(tuple(act["tile"])) + act["direction"]

    def time(e):
        return (e["t_ms"] - start) / 1000

    return dict(
        id=result["slot"],
        p=result["p_hash"],
        e=result["e_hash"],
        events_sha256=result["events_sha256"],
        first_view_ms=start,
        first_shot=at(first),
        shot_image=first["image"],
        shot_s=time(first),
        road_rows=sorted({y for x, y in cells}),
        road_cells=cells,
        second_shot_s=time(archers[1]) if len(archers) > 1 else None,
        medic=at(medic),
        medic_image=medic["image"],
        medic_s=time(medic),
        covered_reference=sorted(FRONT.intersection(zone(medic))),
        covered_earlier=[a["operator"] for a in pre if tuple(a["tile"]) in zone(medic)],
        earlier=[a["operator"] for a in pre],
        confirmations=len(actions),
        stars=result["stars"],
        outcome=result["outcome"],
    )


def records():
    rows = []
    for group, prefix in [("guide9", "guide"), ("lanes3", "lane")]:
        for i in range(1, 4):
            path = Path("runs") / group / "runs" / f"{prefix}-31-{i}"
            rows.append(extract(path))
    must(len({(r["p"], r["e"]) for r in rows}) == 1, "六局 Skill 版本不一致")
    must(len({r["events_sha256"] for r in rows}) == 6, "重复日志")
    return json.loads(json.dumps(rows, ensure_ascii=False))


def audit(check=False):
    data = records()
    path = ROOT / "rows.json"
    if check:
        must(data == study._read(path), "三路覆盖统计不一致")
        return len(data)
    ROOT.mkdir(exist_ok=False, parents=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        "# 3-1 的射程范围和支援代价",
        "",
        "六局的 G-P 和 G-E 文本摘要相同。后面三局在看过失败后，调整了候选生成、朝向、增援顺序和提示，属于工程复测。只取成功回执中的目标格和请求方向，按精英阶段的默认射程旋转，不计技能。未逐格测量实际伤害或治疗。",
        "",
        "首狙覆盖要求至少一个普通道路格在射程内，跳过蓝门、高台和草丛高台。医疗参照点统一取 (6,2)、(7,3)、(7,4)，无论当时是否已有干员。先前覆盖分母为医疗入场前所有确认落点，不保证此刻仍在场。",
        "",
        "|局号|首狙目标|覆盖行|第二狙 / 秒|医疗 / 秒|覆盖参照点数|覆盖先前落点|总确认|结果|",
        "|---|---|---|---:|---:|---:|---|---:|---|",
    ]
    with (ROOT / "by-game.csv").open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(data[0]))
        writer.writeheader()
        for r in data:
            writer.writerow(r)
            end = str(r["stars"]) + " 星" if r["outcome"] == "win" else r["outcome"]
            lines.append(
                f"|{r['id']}|{r['first_shot']}|{r['road_rows']}|{r['second_shot_s'] or '—'}|"
                f"{r['medic_s']}|{len(r['covered_reference'])} / 3|"
                f"{len(r['covered_earlier'])} / {len(r['earlier'])}|{r['confirmations']}|{end}|"
            )
    lines += [
        "",
        "时间从各自首次识别战场算起，取落地回执的墙钟秒数。新顺序将第二名射手提前，医疗随之后移。即使参照点全覆盖，也要核查有无射手超出范围。防线形成速度、射程和医疗保护存在取舍。各组同时改变多项条件，六局不足以作独立因果归因。",
        "",
        "[六局原始量](rows.json) · [逐局表](by-game.csv) · [计算程序](../../../ark/lane_audit.py)",
    ]
    (ROOT / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(data)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--verify", action="store_true")
    print(audit(cli.parse_args().verify))
