"""Offline, guided reading of the registered image and event evidence for the course."""

import argparse
import json
from pathlib import Path

from . import paper_check

ENTRY = "从这里开始.html"
# Each exhibit links to a recorded image. The short edition uses previews for
# everything except the exact PNG that was sent to both conditions in Fig. 8.
ORIGINAL = "guide9/runs/guide-22-3/029-view.png"
CASES = [
    (
        "agent",
        "A",
        "动态决策",
        "耐久下降，已经决定的手势还要发吗？",
        "2-2　·　guide-22-3　·　图 7、附录 B",
        "同一位置，模型先选能天使，再改为艾雅法拉。期间费用从 13 增至 21，控制器只授权了重读后的动作。第二次答复错误地认为两人可以一起支付，二者实际合计需要 33 费。",
        "查看作废的指令与后续改派",
        "guide9",
        "guide-22-3",
        "043-view.png",
        [
            (
                "最初建议",
                "guide9/runs/guide-22-3/043-view.png",
                "043 观察　·　费用 13，耐久 5，首选能天使。",
            ),
            (
                "复拍作废",
                "guide9/runs/guide-22-3/044-pre-drop.png",
                "044 复拍　·　耐久降到 4。这次没有拖放。",
            ),
            (
                "重读战场",
                "guide9/runs/guide-22-3/045-view.png",
                "045 观察　·　候选增加，费用角色优先选择术师。",
            ),
            (
                "落地回执",
                "guide9/runs/guide-22-3/048-feedback.png",
                "048 回执　·　艾雅法拉入场，部署余位由 4 减到 3。",
            ),
        ],
    ),
    (
        "vision",
        "B",
        "视觉感知",
        "卡片重排后，怎样找回夜莺？",
        "模板检索、数字识别与两种相机视角　·　图 3 至 6",
        "两轮早期和第二轮中后段共 103 张不同画面，五项读数与目视标签一致。首轮只建立八人模板，可见卡命中 224/336，第二轮为 303/303。队伍、取帧和模板库都变了。标签由视觉助手读取，尚未独立人工复标。",
        "打开视觉识别明细",
        None,
        None,
        "runs/vision56/report.md",
        [
            (
                "识别中间结果",
                "vision56/sample-r2.png",
                "F1-11 第 016 帧　·　青框标记读数区域，橙框和十字是图像匹配输出。",
            ),
            (
                "卡片重排",
                "coverage/reflow.png",
                "夜莺卡片在讯使和克洛丝出场后，从横坐标 693 移到 640，再移到 627。",
            ),
            (
                "格心误差",
                "grid-holdout/comparison.png",
                "2-4 的十个格心　·　黄十字为目视估读，青叉为普通视角的投影结果。",
            ),
            (
                "医疗范围",
                "coverage/healing.png",
                "E2-E1　·　夜莺朝右，绿色为默认覆盖格。几何覆盖不能证明实际治疗量。",
            ),
        ],
    ),
    (
        "device",
        "C",
        "执行与回执",
        "确认过八次部署，为什么还会再放人？",
        "2-4　·　repair-24-1　·　附录 D、E",
        "同一时间最多放八人。第八人入场后，艾雅法拉所在格变空，干员卡出现冷却标记，余位回升。复测允许累计部署超过八次。智能体另外派出塞雷娅，最终三星。该修改只用于独立复测。",
        "核对第九次部署的手势",
        "repair3",
        "repair-24-1",
        "060-view.png",
        [
            (
                "八人到位",
                "repair3/runs/repair-24-1/051-feedback.png",
                "051 回执　·　八名干员在场，当前余位为 0。",
            ),
            (
                "发现减员",
                "repair3/runs/repair-24-1/060-view.png",
                "060 观察　·　费用 32，余位 1，原术师格空出。",
            ),
            (
                "完成补位",
                "repair3/runs/repair-24-1/063-feedback.png",
                "063 回执　·　塞雷娅在 (4, 2) 朝下，余位回到 0。",
            ),
            (
                "另一类故障",
                "clip-audit/test-F1.jpg",
                "另局 test-F1　·　白框超出屏幕。外推只作离线复核，仍计中断。",
            ),
        ],
    ),
    (
        "skill",
        "D",
        "规则与进化",
        "为什么有 18 费却决定等一等？",
        "41 帧双条件反序复问　·　图 8、表 6 与表 7",
        "第 029 帧只有一个合法落点。不加规则时，首次费用答复担心花完费用，选择等待。加规则后选择医疗。反序复问时两者都部署。41 帧中首次有 9 处差异，复问有 14 处，没有一帧同时满足组内两次相同且组间不同。",
        "对照同帧四次原始答复",
        None,
        None,
        "runs/skill-pairs/index.html#guide-22-3-3",
        [
            (
                "同一张输入",
                ORIGINAL,
                "2-2 第 029 帧　·　夜莺需要 18 费。点击画面可查看本次请求的原始 PNG。",
            ),
            (
                "实机回执",
                "guide9/runs/guide-22-3/032-feedback.png",
                "032 回执　·　夜莺已入场。这是原演习中的真实回执，复问没有控制游戏。",
            ),
            (
                "失败与变异",
                "round2c/runs/E1-E1/014-view.png",
                "另一局 E1-E1　·　13 费预留 9 后仅余 4。变体改为已有阻挡时先补可支付的远程。",
            ),
        ],
    ),
    (
        "test",
        "E",
        "实验与迁移",
        "调整三路站位后，能说协同进化有效吗？",
        "3-1　·　攻略组与工程复测　·　图 12、表 8 与表 9",
        "3-1 攻略组胜 1/3，工程复测三次三星。复测没有更换两份规则，却改变了候选、顺序和方向。正式检验在 2-4，分轴组胜 2/3，交叉组胜 0/3，双侧 Fisher 检验 p = 0.400。工程改进和协同进化分开评分。",
        "看三路复测的八次确认",
        "lanes3",
        "lane-31-1",
        "008-view.png",
        [
            (
                "下路失守",
                "guide9/runs/guide-31-1/027-view.png",
                "攻略组第一局　·　下路敌人已贴近蓝门，下一张观察图耐久下降。",
            ),
            (
                "上中两路告急",
                "guide9/runs/guide-31-1/033-view.png",
                "033 观察　·　上路和中路有敌人逼近，下一帧记录战败。",
            ),
            (
                "两侧交叉火力",
                "lanes3/runs/lane-31-1/036-feedback.png",
                "复测第一局　·　克洛丝朝上，能天使朝下。夜莺覆盖先锋和克洛丝，能天使在范围外。",
            ),
            (
                "阻挡三路",
                "lanes3/runs/lane-31-1/069-feedback.png",
                "069 回执　·　三路都已有近战，八人到位。此局最终三星。",
            ),
        ],
    ),
]


def assets():
    return sorted({src for c in CASES for label, src, text in c[-1]})


def short_name(src):
    if src == ORIGINAL or not src.endswith(".png"):
        return src
    return src[:-4] + ".webp"


def render(root, timeline, compact=False):
    records = {(r["group"], r["slot"]): r for r in timeline["records"]}
    data = []
    for code, role, subject, title, context, body, link, group, slot, dest, frames in CASES:
        if group:
            row = records[group, slot]
            index = next(i for i, item in enumerate(row["items"]) if item["image"] == dest)
            dest = f"runs/action-walk/index.html#{row['digest'][:16]}/{index}"
        gallery = []
        for label, src, caption in frames:
            if not (root / "runs" / src).is_file():
                raise ValueError("缺少导读画面 " + src)
            gallery.append([label, "runs/" + (short_name(src) if compact else src), caption])
        data.append(
            dict(
                id=code,
                role=role,
                subject=subject,
                title=title,
                context=context,
                text=body,
                link=link,
                href=dest,
                images=gallery,
            )
        )
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    return HTML.replace("__CASES__", raw).replace(
        "__EDITION__", "提交版 · 关键帧预览" if compact else "完整证据版 · 实机记录"
    )


HTML = r"""<!doctype html><html lang="zh-CN"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>明日方舟 · 多模态 GUI Agent 实验导读</title>
<style>
*{box-sizing:border-box}html{background:#f3f5f2;color:#173c3c;font:15px/1.7 Arial,"Microsoft YaHei",sans-serif}
body{margin:0 auto;max-width:1490px;padding:0 clamp(15px,4vw,75px) 25px}
nav,header,.bar,footer,.figtop{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
nav{padding:19px 0;border-bottom:1px solid #abc2bd}nav b{font-size:14px;letter-spacing:1px}nav a{font-size:14px}
a{color:#066c62;text-decoration:none;border-bottom:1px solid #9ccac2}a:hover{color:#c74720}
nav div,footer div{display:flex;gap:18px;align-items:center;flex-wrap:wrap}
header{padding:25px 0 19px}h1,h2,p,figure{margin:0}h1{font-size:clamp(24px,3.2vw,42px);letter-spacing:-.028em;line-height:1.3}
.small,small{color:#546968;font-size:13px}header span{color:#426965}header strong{font-size:24px;color:#154441}
button{cursor:pointer;font:inherit;color:inherit;background:transparent;border:1px solid transparent;transition:background-color .15s}
button:focus-visible,a:focus-visible{outline:3px solid #e38b39;outline-offset:3px}
#chapters{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:5px;margin-bottom:18px}
#chapters button{padding:13px 8px;border-bottom:2px solid #aabcb6;color:#3b5958;font-weight:600}
#chapters button b{font-size:14px;display:inline-block;padding-right:9px;color:#63807e}
#chapters button[aria-pressed=true]{color:white;background:#113f42;border-color:#113f42}
#chapters button[aria-pressed=true] b{color:#85efcd}button:hover{background:#dcebe4}
main{background:white;border:1px solid #d8e2df;display:grid;grid-template-columns:minmax(0,1.72fr) minmax(290px,1fr)}
figure{padding:19px}.figtop{margin-bottom:10px}.figtop button{font-size:14px;border-radius:3px;padding:5px 10px}
.figtop button[aria-pressed=true]{background:#e2f3e9;color:#075747;font-weight:bold}#tools{display:flex;gap:4px;flex-wrap:wrap}
#open{display:block;aspect-ratio:16/9;background:#f2f5f4;border:0}img{width:100%;height:100%;object-fit:contain;display:block}
figcaption{font-size:14px;color:#355957;margin-top:12px;min-height:3.1em}
article{padding:clamp(20px,2.25vw,35px);background:#f8fbf8;border-left:1px solid #dae6e3;display:flex;flex-direction:column;gap:15px}
h2{font-size:clamp(23px,2.05vw,31px);line-height:1.45}#copy{color:#34524f;line-height:1.98}
#go{margin-top:auto;display:block;padding:13px 16px;color:#fff;background:#096c62;border:0;align-self:flex-start}
#go:hover{background:#164543}.bar{padding-top:12px;border-top:1px solid #cfddd9;font-size:14px}
.bar button{border:1px solid #b8d4cb;padding:4px 10px}footer{padding:18px 0}footer a{font-size:14px}
@media(max-width:940px){main{grid-template-columns:1fr}article{border-left:0;border-top:1px solid #dae6e3}header{gap:5px}}
@media(max-width:600px){#chapters button{font-size:13px;padding:7px 1px}#chapters button b{display:block;padding:0}nav div{gap:11px}figure{padding:10px}.figtop button{font-size:13px;padding:4px 6px}header span{font-size:14px}header{padding-top:16px}header strong{font-size:19px}#chapters{gap:1px}#chapters button{letter-spacing:-.5px}article{padding:15px}footer div{gap:10px}}
</style></head><body>
<nav><b>计算机视觉　/　多模态 GUI Agent</b><div>
<a href="runs/vision56/review.html">独立复标 ↗</a>
<a href="runs/arrow-audit/index.html">选向复核 ↗</a>
<a href="runs/comparison/index.html">80 局实机对照 ↗</a>
<a href="runs/action-walk/index.html">逐步复盘 ↗</a>
<a href="runs/skill-pairs/index.html">同图复问 ↗</a>
</div></nav>
<header><div><p class="small">__EDITION__　/　官服演习　·　1280 × 720</p>
<h1>明日方舟中的视觉反馈与自主部署</h1></div>
<span><strong>56</strong> 局正式实验　＋　<strong>24</strong> 局补充验证</span></header>
<div id="chapters" role="group" aria-label="选择成员负责的主题"></div>
<main><figure>
<div class="figtop"><div id="tools" role="group" aria-label="选择证据画面"></div><small id="fraction"></small></div>
<a id="open" target="_blank" rel="noopener" aria-label="单独打开画面"><img id="picture" alt=""></a>
<figcaption id="caption" aria-live="polite"></figcaption>
</figure>
<article><p id="context" class="small"></p><h2 id="title"></h2>
<p id="copy"></p><a id="go"></a>
<div class="bar"><button id="prev">← 上一帧</button><small>左右键切换证据</small><button id="next">下一帧 →</button></div></article></main>
<footer><div><a href="附录-决策到回执的实机运行记录.pdf">6 页运行记录 ↗</a>
<a href="runs/paper-check/tables.json">指标与分母 ↗</a>
<a href="docs/课程实验说明.md">复核指南 ↗</a></div><span class="small">A–E 是成员代号，表格内的 C、D、E、F 表示实验条件。</span></footer>
<script id="guided" type="application/json">__CASES__</script>
<script>
"use strict";
const $=s=>document.getElementById(s),cases=JSON.parse($("guided").textContent);
let current=cases[1],pos=0;
function paint(i){
 pos=(i+current.images.length)%current.images.length;
 const [name,path,caption]=current.images[pos];$("picture").src=path;$("picture").alt=name;
 $("open").href=path;$("caption").textContent=caption;$("fraction").textContent=(pos+1)+" / "+current.images.length;
 [...$("tools").children].forEach((b,j)=>b.setAttribute("aria-pressed",j===pos));
}
function show(){
 current=cases.find(c=>c.id===location.hash.slice(1))||cases[1];
 [...$("chapters").children].forEach((b,j)=>b.setAttribute("aria-pressed",cases[j]===current));
 $("title").textContent=current.title;$("context").textContent=current.context;$("copy").textContent=current.text;
 $("go").href=current.href;$("go").textContent=current.link+"　↗";$("tools").replaceChildren();
 current.images.forEach(([label],i)=>{const b=document.createElement("button");b.textContent=label;b.onclick=()=>paint(i);$("tools").append(b)});
 paint(0)
}
cases.forEach(c=>{const b=document.createElement("button"),u=document.createElement("b");u.textContent=c.role;b.append(u,c.subject);b.onclick=()=>{location.hash=c.id};$("chapters").append(b)});
$("prev").onclick=()=>paint(pos-1);$("next").onclick=()=>paint(pos+1);
window.addEventListener("hashchange",show);window.addEventListener("keydown",e=>{if(e.key==="ArrowLeft")paint(pos-1);if(e.key==="ArrowRight")paint(pos+1)});show();
</script></body></html>"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(ENTRY))
    args = parser.parse_args()
    root = Path.cwd()
    paper_check.check()
    html = (root / "runs/action-walk/index.html").read_text(encoding="utf-8")
    tag = '<script type="application/json" id="timeline">'
    if tag not in html:
        tag = '<script id="timeline" type="application/json">'
    timeline = json.loads(html.split(tag)[1].split("</script>")[0])
    args.output.write_text(render(root, timeline), encoding="utf-8")
