"""Standalone local explorer for direction readouts, false detections and video timestamps."""

import argparse
import json
from pathlib import Path

from . import paper_check


def render():
    report = paper_check.directions()
    pairs = paper_check.read("arrow-audit/shape/pairs.json")
    data = json.dumps(dict(rows=pairs, totals=report), ensure_ascii=False, separators=(",", ":"))
    return PAGE.replace("__DATA__", data.replace("<", r"\u003c"))


PAGE = r"""<!doctype html><html lang="zh-CN"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>实机选向复核 · 明日方舟</title>
<style>
*{box-sizing:border-box}html{color:#173739;background:#f3f6f4;font:15px/1.65 Arial,"Microsoft YaHei",sans-serif}
body{max-width:1260px;margin:auto;padding:0 clamp(12px,4vw,58px) 45px}nav,.row,.buttons,aside,.key{display:flex;gap:12px;flex-wrap:wrap;align-items:center}
nav,.row,aside{justify-content:space-between}nav{padding:17px 0;border-bottom:1px solid #c6d7d1}
button,a,select{font:inherit;cursor:pointer;color:#085951}button,select{border:1px solid #b5ccc4;border-radius:4px;padding:6px 11px;background:white}
[aria-pressed=true],button:hover{background:#135954;color:white}button:focus-visible,a:focus-visible{outline:3px solid #db8e37}
a{text-decoration:none;border-bottom:1px solid #a8c2ba}h1,h2,p,figure{margin:0}h1{font-size:clamp(25px,3.5vw,40px);line-height:1.3;margin:19px 0 10px}
h2{font-size:20px}p{color:#446360}small,.small{font-size:13px;color:#56716c}
table{width:100%;text-align:center;border-collapse:collapse;background:white;font-variant-numeric:tabular-nums;margin:17px 0}
td,th{padding:9px 7px;border-bottom:1px solid #d8e4de}th{background:#deebe6;color:#285250;font-size:14px}
td:first-child,th:first-child{text-align:left;padding-left:14px}td:nth-child(4){color:#066155;font-weight:bold}
main{display:grid;grid-template-columns:minmax(230px,1fr) minmax(0,2fr);gap:14px;margin-top:13px}
section,article{background:white;border:1px solid #d8e4de;padding:18px}
article{text-align:center}#shot{display:block;height:202px;width:100%;object-fit:contain;background:#132830;margin:12px auto}
.key{justify-content:center;gap:8px;margin:15px 0}.key div{flex:1;background:#f0f5f3;padding:6px 0}
.key strong{display:block;font-size:21px;line-height:1.45}#old{color:#954b13}#now{color:#0b6b60}#note{text-align:left}
figure{margin-top:10px}figure img{display:block;width:100%}figcaption{margin-top:8px;font-size:14px;color:#456463}
#pick{max-width:100%}#grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(85px,1fr));gap:8px;max-height:345px;overflow:auto}
#grid button{padding:4px;font-size:12px}#grid img{display:block;width:100%;height:73px;object-fit:contain;background:#132830}
article,section{min-width:0}aside{margin:19px 0 10px}.buttons{gap:6px}.small{margin:10px 0}
[hidden]{display:none!important}@media(max-width:800px){main{grid-template-columns:1fr}section,article{padding:11px}#shot{height:154px}th,td{font-size:12px;padding:6px 3px}td:first-child,th:first-child{padding-left:5px}button,select{font-size:13px}.row,nav{gap:7px}#pick{width:100%}body{font-size:14px}}
</style></head><body>
<nav><a href="../../从这里开始.html#vision">← 视觉感知</a><b>选向复核　/　15 场演习</b><a href="shape/pairs.csv">逐次记录 ↗</a></nav>
<h1>白色亮斑，还是选向箭头？</h1>
<p>画面中有爆炸、技能和选向框。原算法寻找粗白连通域。新算法沿菱形框相邻两边找箭头的双臂，再检查外侧是否更暗。识别时两者都看不到指令方向。</p>
<table><thead><tr><th>画面来源</th><th>发出选向</th><th>原方法<br>读到 / 相符</th><th>新方法<br>读到 / 相符</th><th>提前 5 秒<br>新方法读到</th></tr></thead><tbody id="counts"></tbody></table>
<div id="filters" class="buttons"></div>
<main><article>
<div id="label" class="small"></div><h2 id="name"></h2>
<img id="shot" alt="白色箭头局部">
<div id="at" class="small"></div>
<div class="key"><div>原方法<strong id="old"></strong></div><div>新方法<strong id="now"></strong></div><div>指令<strong id="cmd"></strong></div></div>
<p id="note"></p>
</article><section>
<div class="row"><select id="pick" aria-label="选择动作"></select>
<div class="buttons"><button id="prev">← 上一个</button><button id="next">下一个 →</button></div></div>
<figure id="contrast"><a id="open" target="_blank" rel="noopener"><img id="panel" alt="误检时刻及选向过程"></a>
<figcaption id="explain"></figcaption></figure>
<div id="tray"><div id="size" class="small"></div><div id="grid"></div></div>
</section></main>
<aside><h2>如何复核</h2><div class="buttons"><a id="events">本局事件 ↗</a><a href="frozen.json">检测代码摘要 ↗</a><a href="shape/summary.json">统计 ↗</a></div></aside>
<p>每次指令前 1.4 秒到后 1.5 秒为检索窗。至少相邻两帧同向，间隔不超过 150 毫秒，窗内无相反或其他方向的识别结果才算读到。另把窗口整体前移 5 秒，检测没有选向操作的画面。时间为主录屏的画面时间戳。</p>
<p class="small">两次手势由日志定位，画面中的白箭头用于核对第二次手势。相符数按读到并且与目标一致计算。未派发选向的三次操作不进分母。3-1 留作这项检测的跨关复测，游戏策略在此之前已经见过本关。这里没有独立的逐帧人工真值，不能据此推断角色之后的攻击、治疗或存活。</p>
<script type="application/json" id="data">__DATA__</script>
<script>
"use strict";
const $=s=>document.getElementById(s),{rows,totals}=JSON.parse($("data").textContent);
const directions={left:"← 左",right:"→ 右",up:"↑ 上",down:"↓ 下",unreadable:"未读",conflict:"冲突"};
const label=r=>r.slot+"　第 "+r.step+" 步　"+r.operator,sec=ms=>(ms/1000).toFixed(3)+" 秒";
function count(title,r){
 const tr=$("counts").insertRow();
 for(const s of [title,r.sent,r.pilot_read+" / "+r.pilot_agree,r.shape_read+" / "+r.shape_agree,r.early_read]) tr.insertCell().textContent=s
}
count("开发 · 2-2、2-4",totals.development);count("复测 · 3-1",totals.transfer);
const proofs={"fixed-22-2/6":["false-6.jpg","左上是原算法把下方白色特效判成朝下的时刻。右下 106.534 秒，真正的粗白箭头出现在菱形左侧。"],
"fixed-22-3/7":["false-7.jpg","左上 121.937 秒是原算法误读的落地特效。另三格按发生顺序排列，右下 121.570 秒可见上沿箭头。"]};
const id=r=>r.slot+"/"+r.step;
const groups=[["特效误判",r=>!!proofs[id(r)]],["六次相同开局",r=>r.slot.includes("-24-")&&r.step===1],
["3-1 复测",r=>r.group==="transfer"],["原方法未读或冲突",r=>r.pilot_ms===null],["全部选向",r=>true]];
let items=[],index=0,mode=0;
function select(i){
 index=(i+items.length)%items.length;
 const r=items[index];$("pick").selectedIndex=index;
 $("name").textContent=r.operator+"　("+r.tile.join(", ")+")";
 $("label").textContent=r.slot+"　·　第 "+r.step+" 步";
 $("shot").hidden=!r.crop;if(r.crop)$("shot").src="shape/"+r.crop;else $("shot").removeAttribute("src");
 $("at").textContent=r.crop?"箭头局部　·　"+sec(r.shape_ms):"新方法未读出方向";
 for(const [field,key] of [["old","pilot"],["now","shape"],["cmd","requested"]]) $(field).textContent=directions[r[key]];
 $("note").textContent="检索 "+r.n_search+" 帧，新方法有 "+r.shape_hits+" 帧命中。提前窗口 "+r.n_early+" 帧，"+(r.early_ms===null?"未形成可读方向。":"检出 "+directions[r.early]+"。");
 const folder={fixed:"fixed6",edge:"edge3",guide:"guide9",lane:"lanes3"}[r.slot.split("-")[0]];
 $("events").href="../"+folder+"/runs/"+r.slot+"/events.jsonl";
 const proof=proofs[id(r)];$("contrast").hidden=mode!==0;$("tray").hidden=mode===0;
 if(mode===0){$("panel").src=$("open").href=proof[0];$("explain").textContent=proof[1]}
 else{
   $("size").textContent=(index+1)+" / "+items.length+"　·　点击局部图切换动作";
   [...$("grid").children].forEach((b,k)=>b.setAttribute("aria-pressed",k===index));
   const tile=$("grid").children[index],g=$("grid");
   if(tile.offsetTop<g.offsetTop+g.scrollTop||tile.offsetTop+tile.offsetHeight>g.offsetTop+g.scrollTop+g.clientHeight)g.scrollTop=tile.offsetTop-g.offsetTop;
 }
}
function filter(k){
 mode=k;items=rows.filter(groups[k][1]);$("grid").replaceChildren();$("pick").replaceChildren();
 [...$("filters").children].forEach((b,i)=>b.setAttribute("aria-pressed",i===mode));
 items.forEach((r,i)=>{
  $("pick").add(new Option(label(r),String(i)));
  if(!mode)return;
  const b=document.createElement("button");b.title=label(r);b.onclick=()=>select(i);
  if(r.crop){const im=document.createElement("img");im.src="shape/"+r.crop;im.alt=label(r);b.append(im)}
  b.append(r.operator+" · "+r.step);$("grid").append(b)
 });
 select(0)
}
groups.forEach(([t,fn],k)=>{const b=document.createElement("button");b.textContent=t+"　"+rows.filter(fn).length;b.onclick=()=>filter(k);$("filters").append(b)});
$("next").onclick=()=>select(index+1);$("prev").onclick=()=>select(index-1);$("pick").onchange=e=>select(e.target.selectedIndex);
window.addEventListener("keydown",e=>{if(e.target.tagName==="SELECT")return;if(e.key==="ArrowRight")select(index+1);if(e.key==="ArrowLeft")select(index-1)});
filter(0);
</script></body></html>
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("runs/arrow-audit/index.html"))
    args = parser.parse_args()
    args.out.write_text(render(), encoding="utf-8")
