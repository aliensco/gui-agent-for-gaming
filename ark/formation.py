"""对比两张 1280×720 编队截图的固定区域。只读本地 PNG，无设备或执行器接口。"""

import argparse
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np

from vision.images import crop, save_image, similarity

SIZE = (1280, 720)
THRESHOLD = 0.96
# 内容区左上角为原点，矩形为 x, y, w, h。小框避免整卡均值掩盖技能或等级的变化。
SLOTS = {
    f"slot-{i:02}": [x, y, 132, 274]
    for i, (x, y) in enumerate(
        ((x, y) for y in (78, 367) for x in (104, 259, 414, 569, 724, 879)), 1
    )
}
REGIONS = {
    **SLOTS,
    "empty-support": [1029, 72, 148, 288],
    "start-label": [1036, 366, 135, 211],
    "plan": [1036, 579, 135, 51],
    "quick-formation": [864, 16, 307, 50],
}


def _parts(name):
    x, y, _, _ = REGIONS[name]
    if name in SLOTS:
        return {
            "portrait": [x + 5, y + 30, 119, 150],
            "level": [x + 6, y + 203, 47, 45],
            "skill": [x + 88, y + 211, 35, 35],
            "name": [x + 4, y + 249, 126, 21],
        }
    if name == "empty-support":
        return {"plus": [1077, 180, 59, 61], "label": [1036, 325, 129, 32]}
    if name == "start-label":
        return {"text": [1053, 454, 107, 101]}
    return {}


def _load(path):
    path = Path(path)
    data = path.read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("请输入原始 PNG")
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.shape[1::-1] != SIZE:
        raise ValueError("仅支持 1280×720 的游戏内容区，不能带模拟器窗口或黑边")
    return image, dict(file=path.name, sha256=hashlib.sha256(data).hexdigest())


def _check_reference(image):
    # 仅排除明显错图，不能替代人工检查参考页上的文字、阵容与模式。
    for name in REGIONS:
        for rect in (REGIONS[name], *_parts(name).values()):
            if cv2.meanStdDev(crop(image, rect))[1].max() < 15:
                raise ValueError(f"参考图的 {name} 区域缺少可区分的纹理")
    for rect in ([1077, 206, 58, 6], [1104, 182, 5, 55]):
        if (crop(image, rect).min(axis=2) > 229).mean() < 0.75:
            raise ValueError("参考图与空助战位的白色加号不符")
    for name in ("plan", "start-label"):
        b, g, r = cv2.split(crop(image, REGIONS[name]))
        if ((b > 140) & (r < 80) & (g > 88)).mean() < 0.25:
            raise ValueError("参考图与蓝色开始行动区域不符")


def compare(reference, sample):
    """输出模板对照结果。这里的 PLAN 仅为选框名称，不判断关卡或消耗方式。"""
    if any(
        img.shape != (SIZE[1], SIZE[0], 3) or img.dtype != np.uint8 for img in (reference, sample)
    ):
        raise ValueError("参考与待检画面都必须是 1280×720 的 BGR 图")
    _check_reference(reference)
    regions = {}
    for name, rect in REGIONS.items():
        scores = {
            key: similarity(crop(reference, box), crop(sample, box))
            for key, box in {"whole": rect, **_parts(name)}.items()
        }
        score = min(scores.values())
        regions[name] = dict(
            rect=rect,
            similarity=round(score, 6),
            matched=score >= THRESHOLD,
            parts={key: round(value, 6) for key, value in scores.items()},
        )
    return dict(
        mode="offline-template-comparison",
        size=list(SIZE),
        threshold=THRESHOLD,
        matches_reference=all(r["matched"] for r in regions.values()),
        matching_slots=sum(regions[name]["matched"] for name in SLOTS),
        regions=regions,
        stage=None,
        practice_confirmed=False,
        click_authorized=False,
        actions=0,
    )


def _overlay(image, report):
    panel = cv2.copyMakeBorder(image, 0, 66, 0, 0, cv2.BORDER_CONSTANT, value=(32, 25, 16))
    for name, row in report["regions"].items():
        x, y, w, h = row["rect"]
        color = (169, 238, 49) if row["matched"] else (53, 98, 255)
        cv2.rectangle(panel, (x, y), (x + w - 1, y + h - 1), color, 2)
        tag = name[-2:] if name in SLOTS else name.split("-")[0].upper()
        label = f"{tag}  {row['similarity']:.3f}"
        width = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.44, 1)[0][0]
        # PLAN 文字单独保留，得分放在它的下边缘。
        top = y + h if name == "plan" else y
        cv2.rectangle(panel, (x, top), (x + width + 10, top + 20), (32, 25, 16), -1)
        cv2.putText(panel, label, (x + 5, top + 15), 0, 0.44, color, 1, cv2.LINE_AA)
    status = "MATCH" if report["matches_reference"] else "MISMATCH"
    headline = f"{status}    {report['matching_slots']}/12 slots    min. similarity {THRESHOLD:.2f}"
    if report["identical_files"]:
        headline += "    /    Identical PNG files"
    cv2.putText(panel, headline, (16, 747), 0, 0.64, (245, 241, 238), 1, cv2.LINE_AA)
    caption = "Read-only comparison    /    Stage unknown    /    Practice mode unverified    /    No input"
    cv2.putText(panel, caption, (16, 773), 0, 0.54, (195, 188, 180), 1, cv2.LINE_AA)
    return panel


def run(reference, sample, out):
    ref, first = _load(reference)
    image, second = _load(sample)
    report = compare(ref, image)
    report.update(
        reference=first,
        sample=second,
        identical_files=first["sha256"] == second["sha256"],
        overlay="overlay.png",
    )
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    save_image(out / "overlay.png", _overlay(image, report))
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("sample", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="新建结果目录")
    args = parser.parse_args()
    try:
        report = run(args.reference, args.sample, args.out)
    except (OSError, ValueError, cv2.error) as exc:
        parser.error(str(exc))
    print(json.dumps({k: v for k, v in report.items() if k != "regions"}, indent=2))
    return 0 if report["matches_reference"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
