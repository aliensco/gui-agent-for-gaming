"""Explore one fixed 2-4 tile. Train HOG + linear SVM on other experiment families only.

This module is never imported by the game controller. The retrospective design was
chosen after looking at labels. Repeated poses on one map are not independent levels.
"""

import argparse
import csv
import hashlib
from pathlib import Path

import cv2
import numpy as np

from . import pose_test, round2, study
from .pilot import must
from .transfer_report import sha

SOURCE = Path("runs/pressure-audit/reflection/compare.csv")
ROOT = Path("runs/pressure-audit/pose-classifier")
METHODS = ("normal", "mirror", "time_only", "hog")
# Both fixed-script runs share the same first six actions; keep in the same fold.
FAMILIES = {
    "round2c": "正式",
    "fixed6": "固定脚本",
    "edge3": "固定脚本",
    "guide9": "攻略",
    "repair3": "风险复测",
}


def feature(im):
    must(im.shape == (720, 1280, 3), "尺寸不符")
    crop = im[77:197, 378:498].copy()
    digest = hashlib.sha256(crop.tobytes()).hexdigest()
    data = cv2.resize(
        cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), (96, 96), interpolation=cv2.INTER_AREA
    )
    h = cv2.HOGDescriptor((96, 96), (16, 16), (8, 8), (8, 8), 9)
    return digest, h.compute(data).reshape(-1)


def split(samples, group):
    tests = [i for i, r in enumerate(samples) if r["family"] == group]
    blocked = {samples[i]["crop_sha256"] for i in tests}
    train = [
        i for i, r in enumerate(samples) if r["family"] != group and r["crop_sha256"] not in blocked
    ]
    must(bool(train and tests), "缺少训练或复核材料")
    return train, tests


def confusion(rows, mode):
    result = {k: 0 for k in ["tp", "fp", "fn", "tn"]}
    for r in rows:
        result[("tn", "fp", "fn", "tp")[2 * int(r["present"]) + int(r[mode])]] += 1
    return result


def benchmark():
    samples = []
    vectors = []
    for r in pose_test.load(SOURCE):
        if r["present"] == "NA":
            continue
        file = Path("runs") / r["cohort"] / "runs" / r["slot"] / r["image"]
        must(sha(file) == r["sha256"], "图像与目视复核记录不一致")
        digest, x = feature(round2.load(file))
        samples.append(
            dict(
                **r,
                family=FAMILIES[r["cohort"]],
                crop_sha256=digest,
                time_only=int(int(r["start_s"]) > 0),
            )
        )
        vectors.append(x)
    x = np.ascontiguousarray(vectors, dtype=np.float32)
    y = np.array([int(r["present"]) for r in samples], dtype=np.int32)
    metrics = {}
    for group in dict.fromkeys(FAMILIES.values()):
        train, test = split(samples, group)
        must(set(y[train]) == {0, 1}, "训练样本缺少一类")
        svm = cv2.ml.SVM_create()
        svm.setType(cv2.ml.SVM_C_SVC)
        svm.setKernel(cv2.ml.SVM_LINEAR)
        svm.setC(1)
        must(svm.train(x[train], cv2.ml.ROW_SAMPLE, y[train]), "训练失败")
        predicted = svm.predict(x[test])[1].astype(int).reshape(-1)
        for i, v in zip(test, predicted, strict=True):
            must("hog" not in samples[i], "一帧重复预测")
            samples[i]["hog"] = int(v)
        metrics[group] = dict(
            train=len(train),
            test=len(test),
            **{mode: confusion([samples[i] for i in test], mode) for mode in METHODS},
        )
    metrics["all"] = dict(
        train=None, test=len(samples), **{mode: confusion(samples, mode) for mode in METHODS}
    )
    for r in samples:
        must("hog" in r, "未做样本外预测")
    return samples, metrics


def report(out):
    rows, summary = benchmark()
    out.mkdir(exist_ok=False, parents=True)
    with (out / "predictions.csv").open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (out / "summary.json").write_text(study._json(summary), encoding="utf-8")
    lines = [
        "# 固定格局部分类的事后对照",
        "",
        "原双模板和它的镜像扩充在部分姿态下都漏检。这里将问题缩窄到同一关的同一格，在已有目视判断的帧上检验另一种局部分类方法。看过这批样本才设计实验，属于探索性复核。全程离线，不给旧动作补分。",
        "",
        "输入为 (2,1) 附近 120 × 120 的原像素。转灰度并缩到 96 × 96，使用 9 方向直方图，16 × 16 块、8 × 8 步幅和单元。线性 SVM 的 C 固定为 1，未做参数搜索。每次留下一种流程的所有局次，其余流程用于训练。旧固定脚本与白框复测的开局相同，合在一折。若局部裁块完全相同，从本折的训练侧排除。特征不含时间、局号、原型分数或结局。",
        "",
        "|方法|真阳|误报|漏检|真阴|正确 / 样本|",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for title, mode in zip(
        ["原双模板", "补水平镜像", "仅按时间猜测", "HOG + 线性 SVM"], METHODS, strict=True
    ):
        c = summary["all"][mode]
        lines.append(
            "|"
            + title
            + "|"
            + "|".join(map(str, c.values()))
            + f"|{c['tp'] + c['tn']} / {len(rows)}|"
        )
    lines += [
        "",
        "|留出的流程|用于训练|复核|正确检出|误报|漏检|正确排除|",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for k, v in summary.items():
        if k != "all":
            lines.append(
                f"|{k}|{v['train']}|{v['test']}|" + "|".join(map(str, v["hog"].values())) + "|"
            )
    lines += [
        "",
        "时间基线直接把首个采样窗判空，其余窗判有。它能检验出怪时间是否已经解释了大部分结果。SVM 使用额外标注与固定位置先验，任务比全屏模板匹配更窄。即使得分很高，也可能利用了重复关卡的背景或阶段线索。无法据此认定能在新地图、新位置发现所有敌人，更不能据此认定胜率提升。",
        "",
        "[逐帧样本外预测](predictions.csv) · [各折对照](summary.json)",
    ]
    (out / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(summary["all"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, default=ROOT)
    cv2.setNumThreads(1)
    report(cli.parse_args().out)
