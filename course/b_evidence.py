"""Build a read-only evidence index from the verified full package. Standard library only."""

import csv
import hashlib
import html
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FULL = ROOT.parent
RUNS = FULL / "runs"


def read_json(path):
    return json.loads(path.read_bytes())


def records(name):
    with (RUNS / name).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def artifact(path, checks):
    p = RUNS / path
    require(p.resolve().is_relative_to(FULL.resolve()), "引用不在证据目录内")
    value = checks["runs/" + path]
    require(digest(p) == value, path)
    return value


def cost_rows(checks):
    crops = (RUNS / "vision56/review.html").read_text(encoding="utf-8")
    case_data = crops.split('<script id="cases" type="application/json">')[1].split("</script>")[0]
    tiles = {r["id"]: r["images"][2] for r in json.loads(case_data)}
    result = []
    # Selection uses phase only. No reading or error is consulted in the selection rule.
    for entry in records("vision56/quality/predictions.csv"):
        if entry["condition"] != "original":
            continue
        source = entry["path"]
        doc = read_json((RUNS / source).parent / "result.json")
        if doc["phase"] != "test":
            continue
        digest1 = artifact(source, checks)
        require(digest1 == entry["sha256"] and digest1 in tiles, "截图不匹配")
        expected = int(entry["cost"])
        actual = int(entry["cost_pred"]) if entry["cost_pred"] else None
        delta = None if actual is None else actual - expected
        result.append(
            dict(
                stage=doc["stage"],
                slot=doc["slot"],
                image=Path(source).name,
                value=expected,
                ocr=actual,
                delta=delta,
                path=source,
                sha256=digest1,
            )
        )
    require(len(result) == len({r["sha256"] for r in result}), "样本重复")
    return sorted(result, key=lambda x: x["path"]), tiles


def pixel_rows(checks):
    ref = read_json(RUNS / "grid-holdout/summary.json")
    src = f"round2c/runs/{ref['slot']}/{ref['frame']}"
    require(artifact(src, checks) == ref["sha256"], "标定图不符")
    points = records("grid-holdout/points.csv")
    defs = records("grid-holdout/errors.csv")
    result = []
    for point, row in zip(points, defs, strict=True):
        require((row["x"], row["y"]) == (point["x"], point["y"]), "格号不符")
        require(point["frame_sha256"] == ref["sha256"], "标尺图不符")
        left, right, y = [float(point[k]) for k in ("left", "right", "cy")]
        x = (left + right) / 2
        u, v = [float(row[k]) for k in ("predicted_x", "predicted_y")]
        width = right - left
        error = math.hypot(x - u, y - v)
        passed = error < width / 4
        require(width > 0 and round(error, 2) == float(row["error_px"]), "误差不符")
        require(passed == (row["within"] == "True"), "格心判定不符")
        result.append(
            (
                "高台" if row["high"] == "True" else "地面",
                f"({row['x']}, {row['y']})",
                f"({x:g}, {y:g})",
                f"({u:g}, {v:g})",
                f"{error:.2f}",
                f"{width / 4:.2f}",
                passed,
            )
        )
    return src, result


def generate():
    checks = read_json(FULL / "verification/git-samples.json")
    for filename in (
        "vision56/review.html",
        "vision56/quality/predictions.csv",
        "grid-holdout/summary.json",
        "grid-holdout/points.csv",
        "grid-holdout/errors.csv",
        "coverage/observations.json",
        "arrow-audit/measurements.json",
        "arrow-audit/shape/summary.json",
    ):
        artifact(filename, checks)
    rows, tiles = cost_rows(checks)
    source, cells = pixel_rows(checks)
    correct = sum(r["delta"] == 0 for r in rows)
    hits = sum(r[-1] for r in cells)
    ok_cost = len(rows) >= 20 and correct >= math.ceil(0.9 * len(rows))
    ok_grid = len(cells) == 10 and hits >= 9 and sum(r[0] == "高台" for r in cells) == 5
    ob = read_json(RUNS / "coverage/observations.json")
    x = [next(c["center"][0] for c in r["cards"] if c["name"] == "夜莺") for r in ob["stages"]]
    a = read_json(RUNS / "arrow-audit/measurements.json")
    starts = [r for r in a if r["cohort"].endswith("24") and r["step"] == 1]
    land = sum(
        r["operator"] == "讯使"
        and r["tile"] == [1, 3]
        and r["observed"] == r["requested"] == "up"
        and r["confirmed"]
        and r["attempts"] == 1
        for r in starts
    )
    with (ROOT / "B-留出关费用明细.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "关卡",
                "局次",
                "帧",
                "目视标注",
                "程序读数",
                "有符号误差",
                "相对 runs 路径",
                "SHA-256",
            ]
        )
        w.writerows(r.values() for r in rows)
    body = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>B · 视觉验收表</title>
<style>
*{{box-sizing:border-box}}body{{background:#f0f5f3;color:#143b3a;max-width:1100px;margin:0 auto;padding:25px 15px;font:16px/1.75 Arial,'Microsoft YaHei',sans-serif}}
h1,h2,p{{margin:7px 0}}h1{{font-size:clamp(26px,3vw,38px)}}h2{{margin-top:28px;font-size:23px}}a{{color:#006959;text-decoration:underline;text-underline-offset:4px}}
nav,div.cols{{display:flex;justify-content:space-between;align-items:center;gap:14px;flex-wrap:wrap}}
nav{{margin-bottom:25px}}article{{flex:1;background:#fff;border-top:4px solid #007c6e;padding:14px;min-width:205px}}
article b{{display:block;font-size:31px;color:#073d3f}}p,small{{color:#466361}}small{{font-size:14px}}div.cols{{margin-top:20px}}.cols a{{flex:1;min-width:240px}}.cols img{{width:100%;display:block}}
section{{min-width:0;overflow:auto;margin:12px 0 20px}}table{{font-size:15px;background:white;text-align:center;width:100%;border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums}}
th{{background:#174945;color:white}}td,th{{padding:7px 9px;border-bottom:1px solid #dfe9e6}}td img{{display:block;margin:auto;height:47px}}
tr:nth-child(even){{background:#f7fbf9}}tr:hover td{{background:#e1f0e5}}footer{{border-top:1px solid #b9ccc6;margin-top:22px;padding-top:16px}}
</style></head><body>
<nav><a href="../从这里开始.html#vision">← 实验导读</a><a href="#cost">逐帧费用</a><a href="#grid">逐格误差</a><a href="#team">卡片与朝向</a><a href="../runs/vision56/review.html">独立复标 ↗</a></nav>
<h1>B　视觉感知验收表</h1>
<p>对应五人分工方案第 7 页。这里把正式实验的留出关单独列出，不另增样本或改变原始评分。点击帧号或图片可查看完整记录。</p>
<div class="cols">
<article>留出关读费<b>{correct} / {len(rows)}</b>方案建议 20 帧至少 18 帧正确</article>
<article>格心落在容差内<b>{hits} / {len(cells)}</b>方案建议 10 格至少 9 格达标</article>
<article>讯使同格同向首次到位<b>{land} / {len(starts)}</b>与 C 联调，方案建议 5 次至少 4 次</article></div>
<h2 id="cost">费用　·　从已有标注中取全部冻结测试关画面</h2>
<p>按记录中 phase 为 test 选取。2-1 来自首轮，2-4 来自第二轮，含多张同局帧。数值为视觉助手在无预测值画面上的读数，未得到独立人工真值。误差等于程序值减目视值，未知计未通过。此处按不低于 90% 检查全部 {len(rows)} 帧，{"达标" if ok_cost else "未达标"}。</p>
<a href="B-留出关费用明细.csv">导出表格和截图摘要</a>　<a href="../runs/vision56/quality/README.md">缩放与亮度影响</a>　<a href="../ark/real_digits.py">数字识别源码</a>
<section><table><thead><tr><th>关卡</th><th>局号</th><th>原帧</th><th>局部图</th><th>目视</th><th>OCR</th><th>误差</th></tr></thead><tbody>"""
    for r in rows:
        link = "../runs/" + html.escape(r["path"], quote=True)
        body += f"""<tr><td>{r["stage"]}</td><td>{r["slot"]}</td><td><a href="{link}">{r["image"]}</a></td>
<td><img alt="费用区域" src="data:image/png;base64,{tiles[r["sha256"]]}"></td><td>{r["value"]}</td><td>{r["ocr"]}</td><td>{r["delta"]}</td></tr>"""
    body += f"""</tbody></table></section>
<h2 id="grid">2-4　·　五个地面格与五个高台格</h2>
<p>用<a href="../runs/{source}">首张观察图</a>估读边界与纵向中心。预测与估读两点的欧氏距离须严格小于当地格宽的四分之一。按未取整值判断，{"达标" if ok_grid else "未达标"}。只检验普通视角。</p>
<div class="cols"><a href="../runs/grid-holdout/ruler.png"><img src="../runs/grid-holdout/ruler.png" alt="未标预测点的标尺图">估读标尺</a>
<a href="../runs/grid-holdout/comparison.png"><img src="../runs/grid-holdout/comparison.png" alt="格心与误差范围">黄十字为估读，青色叉为投影</a></div>
<section><table><thead><tr><th>类别</th><th>列、行</th><th>估读像素</th><th>预测像素</th><th>误差 px</th><th>容差 px</th><th>通过</th></tr></thead><tbody>"""
    for row in cells:
        body += (
            "<tr>"
            + "".join(f"<td>{val}</td>" for val in (*row[:-1], "是" if row[-1] else "否"))
            + "</tr>"
        )
    body += f"""</tbody></table></section>
<h2 id="team">卡片重排与朝向</h2>
<p>2-2 第二代 E2-E1 中，夜莺卡片中心的横坐标为 {" → ".join(map(str, x))} px。按旧坐标点击可能换成其他卡。参考射程只表示几何覆盖，不直接证明治疗量。</p>
<div class="cols"><a href="../runs/coverage/reflow.png"><img alt="卡栏重排" src="../runs/coverage/reflow.png">出牌前后重新匹配</a>
<a href="../runs/coverage/healing.png"><img alt="夜莺范围" src="../runs/coverage/healing.png">夜莺的默认覆盖格</a></div>
<p>2-4 固定组与选向复测的开局动作相同。六次均要求讯使在 (1,3) 向上，按首次回执加连续白箭头验收。另见<a href="../runs/arrow-audit/index.html">特效误判及跨关复核</a>和<a href="../runs/ark-coordinates/report.md">拖动视角的残差</a>。</p>
<footer>本表读取完整包的现有证据，可在本目录运行 python -B b_evidence.py 重新生成。页面未发起模型或游戏操作。</footer></body></html>"""
    for href in re.findall(r'(?:src|href)="([^"]+)"', body):
        if not href.startswith(("#", "data:")):
            require((ROOT / href.split("#", 1)[0]).is_file(), href)
    (ROOT / "B-视觉验收表.html").write_text(body, encoding="utf-8")
    print(
        "cost",
        correct,
        len(rows),
        "grid",
        hits,
        len(cells),
        "starts",
        land,
        len(starts),
        "reflow",
        x,
    )


if __name__ == "__main__":
    generate()
