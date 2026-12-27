"""Offline one-change ablation of horizontal reflection. No changes to the game controller."""

import argparse
import csv
from pathlib import Path
from unittest.mock import patch

import cv2

from . import pressure, round2, study
from . import pressure_audit as audit
from .pilot import must
from .transfer_report import sha

ROOT = Path("runs/pressure-audit/reflection")


def plan():
    return dict(
        group="edge3",
        target=[2, 1],
        times=list(audit.TIMES),
        source=pressure.SAMPLES,
        threshold=pressure.THRESHOLD,
        transform="append cv2.flip(template, 1)",
        metric="TP, FP, FN, TN, unreadable; evaluate previous and new sessions separately",
        code=sha(Path(__file__)),
        baseline_code=sha(Path(pressure.__file__)),
    )


def initialize():
    ROOT.mkdir(exist_ok=False)
    study._lock(ROOT / "plan.json", plan())


def mark():
    with patch.multiple(audit, ROOT=ROOT / "validation", COHORTS=("edge3",)):
        return audit.mark()


def load(file):
    with file.open(encoding="utf-8-sig", newline="") as fp:
        return list(csv.DictReader(fp))


def compare(base, groups):
    labels = load(base / "labels.csv")
    samples = pressure.templates()
    augmented = [*samples, *(cv2.flip(t, 1) for t in samples)]
    rows = []
    with patch.object(audit, "COHORTS", groups):
        for (f, p), label in zip(audit.points(), labels, strict=True):
            must(all(str(v) == label[k] for k, v in p.items()), "图像身份不符")
            v = label["present"]
            must(v in ("0", "1", "NA"), "缺少目视读数")
            image = round2.load(f / p["image"])
            row = dict(**p, present=v)
            for name, bank in (("normal", samples), ("mirror", augmented)):
                with patch.object(pressure, "templates", return_value=bank):
                    matches = pressure.threats(image, "2-4")
                row[name] = int(any(m["tile"] == audit.TILE for m in matches))
            rows.append(row)
    summary = {}
    for mode in ("normal", "mirror"):
        counts = dict(tp=0, fp=0, fn=0, tn=0, na=0)
        for row in rows:
            v = row["present"]
            counts["na" if v == "NA" else ("tn", "fp", "fn", "tp")[2 * int(v) + row[mode]]] += 1
        summary[mode] = counts
    return rows, summary


def score():
    dev, a = compare(audit.ROOT, audit.COHORTS)
    val, b = compare(ROOT / "validation", ("edge3",))
    must(
        all(
            r["normal"] == int(s["detected"])
            for r, s in zip(dev, load(audit.ROOT / "predictions.csv"), strict=True)
        ),
        "基础版回放不一致",
    )
    with patch.object(audit, "ROOT", ROOT):
        audit.table("compare.csv", dev + val)
    summary = dict(development=a, additional=b)
    (ROOT / "summary.json").write_text(study._json(summary), encoding="utf-8")
    lines = [
        "# 远程敌人的朝向对照",
        "",
        "初次复核发现同一敌人转身后经常漏检。对两张原始模板各加一张水平翻转图，保留原阈值、色彩检查、道路约束和取帧规则。从未使用这项改动控制实机。本实验不推断其他敌人或地图上的性能。",
        "",
        "|画面来源|模板|检出|误报|漏检|排除|看不清|",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for label, results in [("原复核帧", a), ("另三局同关", b)]:
        for mode, counts in results.items():
            lines.append(
                "|"
                + label
                + "|"
                + ("加镜像" if mode == "mirror" else "原版")
                + "|"
                + "|".join(map(str, counts.values()))
                + "|"
            )
    lines += [
        "",
        "原复核图包含发现问题时看过的样本，单列的另三局来自 edge3，取图之前封存改法。三局都来自同一固定脚本、相同的画面位置，不能按独立关卡理解。",
        "",
        "[配对记录](compare.csv) · [新增局次的原像素拼图](validation/sheet-1.png)",
    ]
    (ROOT / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("step", choices=("init", "mark", "score"))
    step = cli.parse_args().step
    cv2.setNumThreads(1)
    if step != "init":
        must(plan() == study._unlock(ROOT / "plan.json"), "复核参数改变")
    print({"init": initialize, "mark": mark, "score": score}[step]())
