"""Build a self-contained offline viewer for genuine same-image C/D model responses."""

import json

from . import field_guide, repeat_pairs, role_swap, round2, round2_maps, skill_pairs, study
from .pilot import must
from .transfer_report import sha

ROOT = skill_pairs.ROOT


def response_view(stage, response):
    action = response["action"]
    trace = response["trace"]
    position = None
    if action and action["type"] == "deploy":
        position = round2_maps.center(
            stage, *action["tile"], high=action["operator"] in round2.HIGH
        )
    answers = {role: record.get("answer", {}) for role, record in trace["roles"].items()}
    return dict(
        action=action,
        position=position,
        ms=trace.get("elapsed_ms"),
        micro=trace["cost_micro_cny"],
        roles=answers,
        trace=trace.get("reason"),
        rejected=trace.get("rejected", []),
    )


def difference(c, d):
    if not c or not d:
        return "请求异常"
    if c == d:
        return "决策相同"
    if c["type"] != d["type"]:
        return "部署与等待"
    if c["operator"] != d["operator"]:
        return "更换干员"
    return "落点或朝向"


def collect():
    summary = skill_pairs.report(False)
    repeat_pairs.report(False)
    plan = study._unlock(ROOT / "pairs.json")
    cases = []
    for case in plan["cases"]:
        stage = case["stage"]
        obs = case["observation"]
        path = field_guide.ROOT / "runs" / case["slot"] / case["image"]
        must(sha(path) == obs["board"]["frame_sha256"], "输入图不匹配")
        answers, raw = {}, {}
        for mode in "CD":
            res = study._read(ROOT / "responses" / (case["id"] + "-" + mode + ".json"))
            raw[mode] = res
            answers[mode] = response_view(stage, res)
        change = difference(answers["C"]["action"], answers["D"]["action"])
        second = {
            m: study._read(ROOT / "repeat" / "responses" / (case["id"] + "-" + m + ".json"))[
                "action"
            ]
            for m in "CD"
        }
        cases.append(
            dict(
                id=case["id"],
                stage=stage,
                slot=case["slot"],
                step=case["step"],
                order=case["order"],
                photo=case["image"],
                sha=obs["board"]["frame_sha256"],
                context=case["context_sha256"],
                hud=obs["hud"],
                history=case["history"],
                cards=[c["name"] for c in obs["state"]["cards"] if c["available"]],
                description=obs["board"]["description"],
                change=change,
                cross=role_swap.mix(obs, raw),
                repeated=second,
                **answers,
            )
        )
    must(len(cases) == summary["all"]["n"], "同帧对照未复核")
    return dict(summary=summary, cases=cases)


def render(data):
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    payload = payload.replace("<", r"\u003c").replace("&", r"\u0026")
    return HTML.replace("__PAIR_PAYLOAD__", payload)


HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>同帧决策对照 · 明日方舟</title>
<style>
*{box-sizing:border-box} :root{color-scheme:light;--ink:#142f3a;--sub:#546c74;--line:#d3dfe1;--c:#1c5dbb;--d:#00745b;--green:#006959} body{margin:0;background:#f2f6f6;font:15px/1.6 "Segoe UI","Microsoft YaHei",sans-serif;color:var(--ink)} a{color:var(--green);text-decoration:none;font-weight:600} a:hover{text-decoration:underline}
header{background:#102e39;color:#fff}nav,.shell{width:min(1460px,94%);margin:auto}nav{display:flex;align-items:center;gap:22px;min-height:60px;padding:12px 0;flex-wrap:wrap}
nav a{color:#90e6ce} nav b{margin-right:auto;letter-spacing:1px}h1{font-size:clamp(23px,3vw,34px);line-height:1.3;margin:10px 0} .intro{padding:25px 0;display:flex;align-items:center;justify-content:space-between;gap:15px;flex-wrap:wrap}.intro p{margin:0;color:var(--sub)}
label,select,button{font:inherit}button,select{background:white;border:1px solid #bbcdd0;border-radius:7px;padding:7px 12px;color:var(--ink);cursor:pointer}button:hover,select:hover{border-color:var(--green)}
:focus-visible{outline:3px solid #d87c0b;outline-offset:3px} .stat{border-left:3px solid var(--green);padding:3px 20px;white-space:nowrap} .stat b{display:block;color:var(--green);font-size:28px;line-height:1.3}
.filters{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:16px}.filters span{margin-left:auto;font-weight:600}.panel,.focus{background:white;border:1px solid var(--line);border-radius:13px;overflow:hidden}
.grid{display:grid;grid-template-columns: minmax(0,1.3fr) minmax(0,1fr);gap:18px;align-items:start}.left{min-width:0}.focus{padding:15px}.top{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:0 0 12px}.top strong{font-size:19px;margin-right:auto}
.pill{display:inline-block;background:#e1f4ef;border-radius:6px;color:#045e51;font-size:14px;padding:3px 11px;font-weight:600} .photo{position:relative;background:#111;aspect-ratio:16/9;overflow:hidden;border-radius:7px}.photo img{width:100%;height:100%;object-fit:contain;display:block}.photo svg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
.info{margin-top:13px;display:flex;flex-wrap:wrap;gap:9px 24px} .line{font-size:14px;margin:6px 0;color:var(--sub)}.side{display:grid;gap:14px;min-width:0}.panel{padding:17px 20px;overflow-wrap:anywhere;border-top:4px solid var(--fg)}
.panel.C{--fg:var(--c)}.panel.D{--fg:var(--d)}.panel h2,.panel h3{margin:0;color:var(--fg)}.panel h2{font-size:16px}.panel h3{font-size:23px;margin:3px 0 8px} .panel p{margin:6px 0;font-size:14px}.panel .meta{display:flex;justify-content:space-between;gap:15px;padding-top:10px;font-size:13px;border-top:1px solid var(--line);color:var(--sub)}
details{margin-top:12px;padding:10px 14px;background:white;border:1px solid var(--line);border-radius:10px}summary{cursor:pointer;font-weight:600}pre{white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.6;color:var(--sub);font:14px/1.7 "Microsoft YaHei",sans-serif}
#tabs{display:flex;gap:7px;flex-wrap:wrap;margin-top:12px}#tabs button{padding:4px 10px;font-size:14px;text-align:left}#tabs button[aria-current=true]{background:var(--ink);color:white;border-color:var(--ink)}#tabs button span{font-size:12px;display:block;opacity:.9}.muted{color:var(--sub)}.sample{margin:25px 0 30px}.sample h2{margin:0;font-size:18px}
#none{padding:45px 0;text-align:center}.hint{font-size:14px;color:var(--sub);margin:14px 0} .hint strong{color:var(--ink)}[hidden]{display:none!important}.links{display:flex;gap:16px;flex-wrap:wrap}
@media (max-width:970px){.grid{grid-template-columns:1fr}.filters span{margin-left:0}.intro{padding:15px 0}nav{gap:10px;font-size:14px}.stat{padding:0 14px}.stat b{font-size:22px}.panel{padding:14px}.focus{padding:10px}}
</style>
</head>
<body>
<header><nav><b>明日方舟　 /　 决策对照</b><a href="../comparison/index.html">返回实机回放</a><a href="pairs.csv" download>下载配对数据</a></nav></header>
<main class="shell">
<div class="intro"><div><h1>同一张截图，规则改变了什么？</h1>
<p>同一模型、同一历史和视觉工具。C 不加载补充规则，D 同时加载空间与费用规则。</p></div>
<div class="stat"><b id="total"></b>有效配对中动作有变化</div></div>
<div class="filters">
<label>关卡 <select id="stage"><option value="">全部</option></select></label>
<label>差异 <select id="kind"><option value="">全部</option><option value="changed">全部变化</option></select></label>
<label>部署前序号 <select id="step"><option value="">全部</option></select></label>
<button id="example">看报告图 8 的夜莺决策</button>
<button id="clear">重置</button><span id="current" aria-live="polite"></span>
<button id="prev" aria-label="上一组">← 上一组</button><button id="next" aria-label="下一组">下一组 →</button>
</div>
<div id="none" hidden>没有符合条件的配对。请调整筛选条件。</div>
<div class="grid" id="grid">
<div class="left">
<div class="focus">
<div class="top"><strong id="label"></strong><span class="pill" id="tag"></span><a id="raw" target="_blank" rel="noopener">打开原图 ↗</a></div>
<div class="photo"><img alt="配对决策的原始演习画面" id="image"><svg viewBox="0 0 1280 720" id="layer" aria-hidden="true"></svg></div>
<div class="info" id="info"></div>
<div class="line" id="recent"></div><div class="line" id="cards"></div>
<div class="hint"><strong>蓝圈 C　绿圈 D</strong>　箭头表示模型建议的朝向。相同落点以同心圆表示。等待或异常时不画标记。</div>
</div>
<details open id="again"><summary>反转询问顺序后，两组还会做出相同选择吗？</summary>
<pre id="repeatText"></pre>
<p class="links"><a id="repeatC" target="_blank" rel="noopener">C 复问原文</a><a id="repeatD" target="_blank" rel="noopener">D 复问原文</a><a href="repeat/pairs.csv" download>下载四次决定</a></p></details>
<details open id="mix"><summary>只换一位角色的答复，会怎样？</summary>
<p id="crosslabel"></p>
<div id="cross" style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:7px"></div>
<p class="hint">用原始答复交叉复算，两个混合条件没有重新请求模型。<a href="../role-swap/actions.csv">下载全部复算结果</a></p></details>
<details><summary>核对识别结果、地图线索和输入摘要</summary><pre id="tool"></pre><div class="links"><a id="events">实机原日志</a><a href="pairs.json">抽样登记</a></div></details>
<details><summary>实验设置与适用范围</summary>
<p>每局在前五次部署前各取首个有效观察。按种子 2026 打乱每对模型调用的先后顺序。每个条件都调用空间和费用两个角色，仲裁只读取当前回复与候选约束。以下链接可查看两份原始规则。</p>
<p class="links"><a href="../../skills/ark/guide-space/SKILL.md">空间规则</a><a href="../../skills/ark/guide-cost/SKILL.md">费用规则</a></p>
<p>截图来自攻略组实际到达的状态。每个条件各问两次，第二次反转顺序。交叉复算只使用第一次回复。模型有随机性，差异不能全部归因于规则。此处从未下发游戏操作，不能按建议推断胜负。</p></details>
</div>
<div class="side" id="side"></div>
</div>
<div class="sample"><h2>浏览配对案例</h2><p class="hint">下列编号为关卡、局次及部署前序号。可用键盘左右方向键切换。</p><div id="tabs"></div></div>
</main>
<script type="application/json" id="source">__PAIR_PAYLOAD__</script>
<script>
"use strict";
const $=id=>document.getElementById(id), data=JSON.parse($('source').textContent), cases=data.cases;
const txt=(tag,value,cls)=>{let n=document.createElement(tag);n.textContent=value;if(cls)n.className=cls;return n};
const directions={up:"上",down:"下",left:"左",right:"右"};
const changed=q=>!["决策相同","请求异常"].includes(q.change);
const result=a=>!a?"没有有效建议":a.type==="wait"?"本帧等待":a.operator+"  ("+a.tile.join(", ")+")  朝"+directions[a.direction];
function choices(select,field){[...new Set(cases.map(q=>q[field]))].sort().forEach(x=>$(select).add(new Option(String(x),String(x))))}
choices("stage","stage");choices("kind","change");choices("step","step");
function svg(name,attrs){const el=document.createElementNS("http://www.w3.org/2000/svg",name);for(const [k,v] of Object.entries(attrs))el.setAttribute(k,v);$("layer").append(el)}
function overlay(mode,r,same){
 if(!r.position)return;const [x,y]=r.position, a=r.action;
 const color=mode==="C"?"#70b5ff":"#58ffc5",scale=mode==="C"&&same?1.52:1;
 const angle={left:180,up:-90,right:0,down:90}[a.direction];
 const attr={transform:"translate("+x+" "+y+") rotate("+angle+") scale("+scale+")","stroke-linejoin":"round"};
 for(const [stroke,w] of [["#0a1f2c",10],[color,6]]){
   svg("circle",{...attr,cx:0,cy:0,r:30,fill:"none",stroke,"stroke-width":w});
   svg("path",{...attr,d:"M30 0 H68 M53 -14 L68 0 L53 14",fill:"none",stroke,"stroke-width":w})}
}
function panel(mode,q){
 const r=q[mode],card=document.createElement("article"),p=r.roles.spatial||{},e=r.roles.resource||{};
 card.className="panel "+mode;
 card.append(txt("h2",mode+(mode==="C"?"　未加载补充 Skill":"　已加载补充 Skill")),txt("h3",result(r.action)));
 for(const [title,reason] of [["空间",p.reason],["费用",e.reason]]){
   let line=txt("p","");line.append(txt("b",title+"　"),document.createTextNode(reason||"未取得有效说明"));card.append(line)
 }
 let choices=(e.priority||[]).join(" → ")||"无";
 card.append(txt("p","优先级　"+choices+"　　留费 "+(e.reserve??"—"),"muted"));
 if(r.rejected.length)card.append(txt("p","被拒绝的候选　"+r.rejected.join("、"),"muted"));
 let m=txt("div","","meta"),link=txt("a","原始回复 ↗");link.href="responses/"+q.id+"-"+mode+".json";link.target="_blank";link.rel="noopener";
 m.append(txt("span",(r.ms==null?"耗时未知":(r.ms/1000).toFixed(2)+" 秒")+"　·　"+(r.micro==null?"计费未知":"¥"+(r.micro/1e6).toFixed(5))),link);card.append(m);$("side").append(card)
}
let filtered=[],idx=0;
function show(i){
 idx=(i+filtered.length)%Math.max(1,filtered.length);const q=filtered[idx];
 $("none").hidden=!!q;$("grid").hidden=!q;$("current").textContent=q?(idx+1)+" / "+filtered.length:"0 / 0";
 $("next").disabled=$("prev").disabled=filtered.length<2;
 const valid=filtered.filter(t=>t.change!=="请求异常");
 $("total").textContent=valid.filter(changed).length+" / "+valid.length;
 $("tabs").replaceChildren();
 filtered.forEach((v,j)=>{let b=txt("button",v.stage+"  第"+v.slot.split("-").pop()+"局 · "+v.step);b.append(txt("span",v.change));b.setAttribute("aria-current",String(j===idx));b.onclick=()=>show(j);$("tabs").append(b)});
 if(!q)return;
 const path="../guide9/runs/"+q.slot+"/";
 $("label").textContent=q.slot+"　/　第 "+q.step+" 次部署前";$("tag").textContent=q.change;
 $("image").src=$("raw").href=path+q.photo;$("events").href=path+"events.jsonl";
 $("info").replaceChildren(...["费用 "+q.hud.cost,"余位 "+q.hud.slots,"耐久 "+(q.hud.life??"—"),"击杀 "+(q.hud.kills??"—")+" / "+(q.hud.total??"—")].map(s=>txt("b",s)));
 $("recent").textContent="最近确认　"+(q.history.map(result).join(" → ")||"尚未部署");
 $("again").hidden=!q.repeated;
 if(q.repeated){
    const vals=[q.C.action,q.D.action,q.repeated.C,q.repeated.D], [c,d,c2,d2]=vals.map(result);
    const label=!vals.every(Boolean)?"存在无效回复":c!==c2||d!==d2?"相同设置下动作有波动":c!==d?"两次差异一致":"四次选择一致";
    $("repeatText").textContent=label+"\nC　首次 "+c+"　复问 "+c2+"\nD　首次 "+d+"　复问 "+d2;
    for(const m of ["C","D"]) $("repeat"+m).href="repeat/responses/"+q.id+"-"+m+".json";
 }
 $("cards").textContent="可用候选　"+(q.cards.join("、")||"无");
 $("tool").textContent=q.description+"\n\n原图　"+q.photo+"\n顺序　"+q.order.join(" → ")+"\n图像 SHA-256　"+q.sha+"\n上下文 SHA-256　"+q.context;
 $("side").replaceChildren();$("layer").replaceChildren();
 $("crosslabel").textContent=q.cross.options.length+" 个可行部署　·　"+q.cross.category;
 $("cross").replaceChildren();
 for(const [k,v] of Object.entries(q.cross.cells)){
   const tile=txt("div","");tile.style.cssText="background:#edf5f5;padding:8px 11px;border-radius:6px;overflow-wrap:anywhere";
   tile.append(txt("div","空间 "+k[0]+"　费用 "+k[1],"line"),txt("b",result(v)));$("cross").append(tile)
 }
 for(const mode of ["C","D"]){panel(mode,q);overlay(mode,q[mode],String(q.C.position)===String(q.D.position))}
}
function filter(first=false){
 let s=$("stage").value,k=$("kind").value,p=$("step").value;
 filtered=cases.filter(q=>(!s||s===q.stage)&&(!p||p===String(q.step))&&(!k||(k==="changed"?changed(q):k===q.change)));
 show(first?Math.max(0,filtered.findIndex(changed)):0)
}
for(const key of ["stage","kind","step"])$(key).onchange=()=>filter();
$("clear").onclick=()=>{for(const key of ["stage","kind","step"])$(key).value="";filter(true)};
$("example").onclick=()=>{$("clear").click();const i=filtered.findIndex(q=>q.id==="guide-22-3-3");if(i>=0)show(i)};
$("prev").onclick=()=>show(idx-1);$("next").onclick=()=>show(idx+1);
document.addEventListener("keydown",ev=>{if(ev.target.tagName==="SELECT")return;if(ev.key==="ArrowLeft")show(idx-1);if(ev.key==="ArrowRight")show(idx+1)});
if (location.hash==="#guide-22-3-3") $("example").click(); else filter(true)
</script></body></html>"""


if __name__ == "__main__":
    page = ROOT / "index.html"
    page.write_text(render(collect()), encoding="utf-8")
    print(page)
