"""Build the small email edition from a verified, unpacked archive, without private files."""

import argparse
import csv
import hashlib
import io
import json
import posixpath
import re
import zipfile
from pathlib import Path
from urllib.parse import unquote

from PIL import Image

from . import action_walk, briefing, paired_view, study_compare
from .round2_verify import load_manifest, require
from .transfer_report import sha

COHORTS = ("formal28", "round2c", "fixed6", "guide9", "repair3", "edge3", "lanes3")
ROOTS = (
    "ark/",
    "skills/ark/",
    "agents/",
    "vision/",
    "evaluation/",
    "environment/",
    "evolution/",
    "runs/round2c-revisions/",
    "runs/skill-pairs/",
    "runs/latency/",
    "runs/round2-support/",
    "runs/vision56/",
    "runs/ark-coordinates/",
    "runs/grid-holdout/",
    "runs/hud-followup/",
    "runs/practice-r1/",
    "runs/practice-r2/",
    "runs/coverage/",
    "runs/role-swap/",
    "runs/paper-check/",
    "runs/arrow-audit/",
    "runs/lineage/",
    "runs/pressure-audit/",
    "runs/clip-audit/",
    "runs/plane-check/",
    "runs/visual-labels/",
    "runs/formal28-stats/",
    "runs/round2c-stats/",
    "runs/contribution/",
    "data/round2-safe/",
    "data/formal28/",
)
TEXT = {".json", ".jsonl", ".csv", ".yaml", ".md", ".py", ".txt"}
CODE = {
    "requirements.txt",
    "contracts.py",
    "ports.py",
    "config.yaml",
    "pyproject.toml",
    "verification/runtime.txt",
    "docs/两轮实验-代码与资料来源.md",
    "docs/课程实验说明.md",
    "docs/攻略与同帧对照.md",
    "docs/tasks.md",
    "runs/arrow-audit/index.html",
    "runs/vision56/review.html",
}
PAGES = ("runs/comparison/index.html", "runs/skill-pairs/index.html", "runs/action-walk/index.html")
RAW_EXAMPLE = "guide-22-3-3"


def load_payload(path, element):
    s = path.read_text(encoding="utf-8")
    match = re.search(
        r'<script id="' + element + r'" type="application/json">(.*?)</script>', s, re.S
    )
    if not match:
        match = re.search(
            r'<script type="application/json" id="' + element + r'">(.*?)</script>', s, re.S
        )
    require(bool(match), "找不到页面数据")
    return json.loads(match[1])


def select(name):
    if name in CODE or name.startswith("tests/test_ark") and name.endswith(".py"):
        return True
    if (name.startswith("tests/test_course_") and name.endswith(".py")) or name in {
        "tests/test_clip_geometry.py",
        "tests/test_plane_check.py",
    }:
        return True
    if name.startswith("计算机视觉26秋") and name.endswith(".pdf"):
        return True
    if name.startswith("附录-决策") and name.endswith(".pdf"):
        return True
    if name.startswith(
        ("runs/clip-audit/", "runs/plane-check/", "runs/arrow-audit/")
    ) and name.endswith(".jpg"):
        return True
    if name.startswith(
        ("runs/pressure-audit/", "runs/coverage/", "runs/vision56/", "runs/ark-coordinates/")
    ) and name.endswith(".png"):
        return True
    if name == "runs/grid-holdout/comparison.png":
        return True
    if name.startswith(("data/formal28/", "data/round2-safe/")) and name.endswith(".png"):
        return name != "data/round2-safe/formation.png"
    if name.startswith("runs/") and name.split("/")[1] in COHORTS:
        return Path(name).suffix in TEXT
    return name.startswith(ROOTS) and Path(name).suffix in TEXT


def compact_views(root):
    images = {}
    overview = load_payload(root / PAGES[0], "records")
    walk = load_payload(root / PAGES[2], "timeline")
    require(len(walk["records"]) == 80 and not walk["compact"], "缺少逐步决策轨迹")
    walk["compact"] = True
    for r in walk["records"]:
        if not r["example"]:
            continue
        for item in r["items"]:
            for name in (item["image"], item["feedback"] or item["selector"] or item["pre"]):
                if name:
                    src = f"runs/{r['group']}/runs/{r['slot']}/{name}"
                    images[src] = (416, 46)
    pairs = load_payload(root / PAGES[1], "source")
    require(len(overview["rows"]) == 80 and not overview["preview"] and pairs["cases"], "缺少证据")
    for row in overview["rows"]:
        row["video"] = row["continuation"] = ""
        for k in ("battle", "front", "healer", "end"):
            name = unquote(row[k] or "")
            if not name:
                continue
            require(name.startswith("../") and name.endswith(".png"), "图像路径无效")
            src = "runs/" + name[3:]
            images.setdefault(src, (368, 44))
            row[k] = name[:-4] + ".webp"
    for case in pairs["cases"]:
        src = "runs/guide9/runs/" + case["slot"] + "/" + case["photo"]
        images[src] = (672, 58)
    for src in briefing.assets():
        if "/runs/" in src and src != briefing.ORIGINAL:
            images["runs/" + src] = (900, 69)
    view = study_compare.html(overview)
    view = view.replace("离线报告", "邮件版 · 关键帧").replace(
        "演习对照与逐局回放", "演习对照与逐局关键帧"
    )
    view = view.replace("等待录像", "本版提供关键帧，完整版另存录像").replace("播放主片", "主片")
    view = view.replace(
        'id="notice"></div>',
        'id="notice"><p>照片为缩小预览。原图摘要和录像登记见逐局日志。完整包另存原始画面与脱敏录像。</p></div>',
    )
    paired = paired_view.render(pairs)
    paired = paired.replace("path+q.photo;", "path+q.photo.replace(/\\.png$/,'.webp');")
    paired = paired.replace("打开原图", "查看预览").replace("返回实机回放", "返回逐局关键帧")
    paired = paired.replace(
        '$("events").href=path+"events.jsonl";',
        '$("events").href=path+"events.jsonl";'
        'if(q.id==="guide-22-3-3"){$("raw").href=path+q.photo;$("raw").textContent="打开原始 PNG ↗";}'
        'else{$("raw").textContent="查看预览 ↗";}',
    )
    paired = paired.replace(
        "同一模型、同一历史和视觉工具。",
        "邮件版显示压缩预览，实际请求使用原图。同一模型、同一历史和视觉工具。",
    )
    csvfile = io.StringIO(newline="")
    writer = csv.writer(csvfile)
    writer.writerow(overview["columns"].values())
    for r in overview["rows"]:
        writer.writerow(
            [
                (
                    "'" + v
                    if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@"))
                    else v
                )
                for v in (r[k] for k in overview["columns"])
            ]
        )
    return (
        images,
        {
            briefing.ENTRY: briefing.render(root, walk, compact=True).encode(),
            PAGES[0]: view.encode(),
            PAGES[1]: paired.encode(),
            PAGES[2]: action_walk.render(walk).encode(),
            "runs/comparison/episodes.csv": csvfile.getvalue().encode("utf-8-sig"),
        },
        pairs,
    )


def webp(path, width, quality):
    io_raw = io.BytesIO()
    with Image.open(path) as im:
        im.thumbnail((width, width), Image.Resampling.LANCZOS)
        im.convert("RGB").save(io_raw, "WEBP", quality=quality, method=4)
    return io_raw.getvalue()


def compact_figures(root, manifest, required, generated):
    """Shrink diagnostic illustrations separately from the logged gameplay frames."""
    targets = {}
    for name in sorted(required):
        if not name.startswith("runs/") or not name.endswith(".png"):
            continue
        require(sha(root / name) == manifest[name], "图例来源发生变化")
        key = name[:-4] + ".webp"
        generated[key] = webp(root / name, 1480, 82)
        targets[name] = dict(sha256=manifest[name], preview=key)
        required.remove(name)
    present = required | generated.keys()
    for name in sorted(required):
        if not name.endswith(".md"):
            continue
        source = (root / name).read_text(encoding="utf-8")
        require(sha(root / name) == manifest[name], "文档来源发生变化")

        def replace_link(match):
            label, path = match.groups()
            if path.startswith(("http:", "https:", "#", "mailto:")):
                return match[0]
            raw = unquote(path.split("#", 1)[0])
            ref = posixpath.normpath(posixpath.join(posixpath.dirname(name), raw))
            if ref in targets:
                return f"[{label}]({path[:-4]}.webp)"
            if ref in present or any(n.startswith(ref + "/") for n in present):
                return match[0]
            if ref in {"runs/formal28-stats/index.html", "runs/round2c-stats/index.html"}:
                return f"[{label}](../runs/comparison/index.html)"
            require(ref in manifest and ref.startswith("docs/"), "链接无对应材料 " + ref)
            return f"{label}（完整包内的 `{ref}`）"

        text = re.sub(r"\[([^\]\n]+)\]\(([^)\n]+)\)", replace_link, source)
        if text != source:
            generated[name] = text.encode()
            required.remove(name)
    generated["verification/figures.json"] = json.dumps(
        targets, ensure_ascii=False, indent=2
    ).encode()


INTRO = """# 明日方舟多模态 GUI Agent · 提交版

请先解压。浏览器打开[从这里开始](从这里开始.html)，可从五个问题跳到真实图像、回执和模型决策。根目录含同名报告 PDF 和附录中的真实运行记录。无需登录、模拟器或 API 密钥。

- [80 局实机对照](runs/comparison/index.html) 可按关卡和组别查看部署顺序、耐久、调用量及关键帧。
- [逐步复盘](runs/action-walk/index.html) 展示决策、回执以及触控参数，可在十场示例中配合关键帧查看。
- [独立复标页](runs/vision56/review.html) 只显示原始读数局部，可自行抽查数据并导出。复算方法见 [实验说明](docs/课程实验说明.md)。
- [选向箭头复核](runs/arrow-audit/index.html) 可对照实机箭头、特效误判及跨关复测。该页仅离线读图。
- [同帧决策](runs/skill-pairs/index.html) 可逐帧对照两个角色在有无补充规则时的建议。该页为模型复询，没有额外游戏操作。
- [作者分工和来源](docs/两轮实验-代码与资料来源.md)、[攻略转化](docs/攻略与同帧对照.md) 和 [运行说明](docs/课程实验说明.md)。
- [报告表格复算](runs/paper-check/README.md) 说明如何从原始记录取得各项指标和小样本检验。仅使用 Python 标准库。
- 各局的 events.jsonl、result.json、ticket.json、settings.json 及 video.json 按原目录保留。首轮和第二轮的汇总与排名见各自的 runs 文件夹。第一轮第 9 局的私密尾段未分发，第二轮第 12 局原始录屏中断。两局都不算自主胜利。
- [关键帧清单](verification/previews.csv) 对应完整包内的原图摘要。WebP 为缩小预览，引用日志中的原 SHA-256 不随预览改变。图 8 的 [原始 PNG](runs/guide9/runs/guide-22-3/029-view.png) 随包保留，可从[同图复问示例](runs/skill-pairs/index.html#guide-22-3-3)打开并核对四次请求的图片摘要。图例的原始摘要见 verification/figures.json。
- `python -B verify_submission.py` 仅依赖 Python 3.11 或以上标准库，检查本版文件、日志、摘要和汇总计数。只读运行，不联网。

完整复核命令适用于另外保留的完整证据包。为便于直接提交，本版不含 MP4、全部原始 PNG、完整实机标定数据、早期调试材料和完整包专用的可编辑报告。部分代码、日志及文档中引用的原始文件仅在完整包内。打印的附录直接节选自实机记录。
"""


def build(dest):
    root = Path.cwd()
    manifest = load_manifest(root / "verification/sha256.json")
    required = set(k for k in manifest if select(k))
    require("verify_submission.py" in manifest, "需要随包提供轻量检查脚本")
    required.add("verify_submission.py")
    images, generated, pairs = compact_views(root)
    compact_figures(root, manifest, required, generated)
    one = next(c for c in pairs["cases"] if c["id"] == RAW_EXAMPLE)
    required.add("runs/guide9/runs/" + one["slot"] + "/" + one["photo"])
    generated["README.md"] = INTRO.encode()
    rows = io.StringIO(newline="")
    writer = csv.writer(rows)
    writer.writerow(["source", "original_sha256", "preview", "width_limit", "webp_quality"])
    for src, (w, q) in sorted(images.items()):
        require(src in manifest and sha(root / src) == manifest[src], "预览原图不符")
        key = src[:-4] + ".webp"
        generated[key] = webp(root / src, w, q)
        writer.writerow([src, manifest[src], key, w, q])
    generated["verification/previews.csv"] = rows.getvalue().encode("utf-8-sig")
    require(not required & set(generated), "重复文件")
    checks = {}
    with zipfile.ZipFile(dest, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=7) as z:
        for name in sorted(required | generated.keys()):
            if name in required:
                data = (root / name).read_bytes()
                require(hashlib.sha256(data).hexdigest() == manifest[name], "来源文件变化")
            else:
                data = generated[name]
            checks[name] = hashlib.sha256(data).hexdigest()
            z.writestr(name, data)
        z.writestr("verification/submission.json", json.dumps(checks, ensure_ascii=False, indent=2))
    with zipfile.ZipFile(dest) as z:
        require(z.testzip() is None, "压缩文件损坏")
    print(dest, len(checks), dest.stat().st_size)


if __name__ == "__main__":
    opt = argparse.ArgumentParser(description=__doc__)
    opt.add_argument("zip", type=Path)
    build(opt.parse_args().zip)
