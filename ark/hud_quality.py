"""Paired offline sensitivity test. Changes neither registered predictions nor controls."""

import argparse
import csv
import hashlib
import json
from pathlib import Path

from . import paper_check

FIELDS = ("kills", "total", "life", "cost", "slots")
TITLES = {
    "original": "原始 PNG",
    "jpeg": "JPEG，质量 70",
    "half": "缩至 640 × 360 后恢复",
    "shift": "右移 6 px、下移 3 px",
    "dim": "各通道乘 0.7",
}
SAMPLES = "vision56/quality"
NORMAL = "vision56/normalize"


def white_reference(image):
    """Estimate the white level from the pause icon alone. No access to the perturbation."""
    import cv2
    import numpy as np

    if image.shape != (720, 1280, 3) or image.dtype != np.uint8:
        raise ValueError("Expected BGR at 1280 × 720")
    white = image[35:73, 1185:1234].min(axis=2)
    ref = int(np.percentile(white, 95))
    if 128 <= ref < 245:
        return cv2.convertScaleAbs(image, alpha=255 / ref), ref
    return image, ref


def samples():
    """Use the existing independent files without selecting for recognition success."""
    sources = (
        ("vision56/frames.csv", "_truth", "file"),
        ("hud-followup/predictions.csv", "", "image"),
    )
    known = set()
    for name, suffix, key in sources:
        for r in paper_check.rows(name):
            if suffix and r["hud_sheet"] != "True":
                continue
            cohort = "formal28" if r.get("round") == "1" else "round2c"
            digest = r["sha256"]
            paper_check.need(digest not in known, "重复图片")
            known.add(digest)
            yield {
                "path": f"{cohort}/runs/{r['slot']}/{r[key]}",
                "sha256": digest,
                "label": {f: int(r[f + suffix]) for f in FIELDS},
            }


def images():
    from .real_digits import _load

    for record in samples():
        image, digest = _load(paper_check.ROOT / record["path"])
        paper_check.need(digest == record["sha256"], "图像摘要不符")
        yield record, image


def variants(image):
    """One changed factor at a time. Never append these images to any experiment."""
    import cv2
    import numpy as np

    yield "original", image
    ok, jpg = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 70])
    paper_check.need(ok, "不能编码 JPEG")
    yield "jpeg", cv2.imdecode(jpg, cv2.IMREAD_COLOR)
    small = cv2.resize(image, (640, 360), interpolation=cv2.INTER_AREA)
    yield "half", cv2.resize(small, (1280, 720), interpolation=cv2.INTER_LINEAR)
    move = np.float32([[1, 0, 6], [0, 1, 3]])
    yield "shift", cv2.warpAffine(image, move, (1280, 720), borderMode=cv2.BORDER_REPLICATE)
    yield "dim", cv2.convertScaleAbs(image, alpha=0.7)


def summarize(rows):
    rows = list(rows)
    result = {}
    for name in TITLES:
        matched = [r for r in rows if r["condition"] == name]
        correct, rejected, wrong = 0, 0, 0
        complete = 0
        for row in matched:
            n = 0
            for f in FIELDS:
                v = row[f + "_pred"]
                if v in (None, ""):
                    rejected += 1
                elif int(v) == int(row[f]):
                    correct += 1
                    n += 1
                else:
                    wrong += 1
            complete += n == len(FIELDS)
        result[name] = dict(
            frames=len(matched), correct=correct, rejected=rejected, wrong=wrong, complete=complete
        )
    return result


def check(normalize=False):
    source = NORMAL if normalize else SAMPLES
    records = paper_check.rows(source + "/predictions.csv")
    original = {(r["sha256"], name): r for r in samples() for name in TITLES}
    for r in records:
        t = original.pop((r["sha256"], r["condition"]))
        paper_check.need(t["path"] == r["path"], "来源图变化")
        paper_check.need(t["label"] == {k: int(r[k]) for k in FIELDS}, "标注变化")
        paper_check.need(len(r["bgr_sha256"]) == 64, "像素摘要无效")
    paper_check.need(not original, "缺少图像或条件")
    result = summarize(records)
    paper_check.need(result == paper_check.read(source + "/summary.json"), "敏感性汇总错误")
    if normalize:
        plain = paper_check.rows(SAMPLES + "/predictions.csv")
        for a, b in zip(plain, records, strict=True):
            paper_check.need(
                all(a[k] == b[k] for k in ("sha256", "condition", "bgr_sha256")), "配对图像发生变化"
            )
            paper_check.need(0 <= int(b["white"]) <= 255, "参考亮度超限")
    return result


def build(out, normalize=False):
    import cv2

    from .transfer_vision import read_hud

    cv2.setNumThreads(1)
    out.mkdir(exist_ok=False, parents=True)
    records = []
    for item, image in images():
        for mode, frame in variants(image):
            corrected, ref = white_reference(frame) if normalize else (frame, None)
            prediction = read_hud(corrected)
            records.append(
                dict(
                    path=item["path"],
                    sha256=item["sha256"],
                    condition=mode,
                    bgr_sha256=hashlib.sha256(frame.tobytes()).hexdigest(),
                    **({"white": ref} if normalize else {}),
                    **item["label"],
                    **{key + "_pred": prediction[key] for key in FIELDS},
                )
            )
    with (out / "predictions.csv").open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)
    totals = summarize(records)
    (out / "summary.json").write_text(
        json.dumps(totals, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    note = [
        "# 识别器对截图质量有多敏感",
        "",
        "同一批 103 张实机原图逐张处理，每次只改一个条件。从原图读取的标签保持不变。五项包括已处理数、总数、耐久、费用及余位。读出错误与拒识分开计数。每行分母为 515 项或 103 帧。每一行都是重复测量。",
        "",
        "|输入|读对|拒识|读错|五项全对帧数|",
        "|---|---:|---:|---:|---:|",
    ]
    for mode, r in totals.items():
        note.append(f"|{TITLES[mode]}|{r['correct']}|{r['rejected']}|{r['wrong']}|{r['complete']}|")
    if normalize:
        note[0] = "# 用暂停键估计白色亮度后再读数字"
        note.extend(
            [
                "",
                "这是看到七成亮度条件下的失败后，另做的离线配对修复。先从每张输入图的右上角暂停键取样，对每个像素取三个通道的最小值，再取区域的第 95 百分位作为白色参考。若参考值在 128 至 244 之间，图像乘以 255 除以参考值，否则保持原样。没有给校正函数提供测试条件或正确读数。",
                "",
                "与[原方法](../quality/README.md)比较时，输入文件及变换后的像素摘要逐条一致。全局调暗是人为设置，暂停键也按同样比例变暗，真实的局部阴影和遮挡不一定服从这个假设。此修复未用于实战，不改变任何对局结果，未在新设备上检验。",
            ]
        )
    note.extend(
        [
            "",
            "JPEG 以质量 70 编码后立即解码。缩小用面积插值，恢复用双线性插值。平移时外缘复制，识别区域坐标不跟随平移。亮度在 8 位 BGR 图上统一乘 0.7 后取整。所有条件调用实机时同一数字识别函数，未重设阈值。",
            "",
            "该对照展示识别器对图像处理的敏感性。变化来自离线变换，没有额外开局，结果不能换算成实机误读率。实际控制使用 1280 × 720 的原始 PNG。若换设备、缩放或改图像链路，需重新校准数字区域和阈值。",
            "",
            "[逐项输出](predictions.csv) 含原文件 SHA-256 和变换后的 BGR 像素摘要。在完整包根目录运行 python -B -m ark.hud_quality --out review/quality 可重复图像测试。不同 OpenCV 版本和 JPEG 实现可能导致像素细节变化。",
        ]
    )
    if normalize:
        note[-1] = note[-1].replace("--out review/quality", "--normalize --out review/normalize")
    (out / "README.md").write_text("\n".join(note) + "\n", encoding="utf-8")
    return totals


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--normalize", action="store_true")
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    print(build(args.out, args.normalize) if args.out else check(args.normalize))
