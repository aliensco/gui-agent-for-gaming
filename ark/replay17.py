"""Rebuild the offline, source-checked 1-7 pilot viewer. No browser, server or device."""

import hashlib
import json
from pathlib import Path

ROOT = Path("runs/ark-17-pilot")
PHASES = ("before", "drag", "hover", "selector", "arrow", "after")
# Manual reading of the selected card's printed deployment cost on each decision frame.
CARDS = {"山": 10, "能天使": 13, "煌": 23, "艾雅法拉": 20}


def verify(file, digest):
    with file.open("rb") as data:
        if hashlib.file_digest(data, "sha256").hexdigest() != digest:
            raise ValueError(f"文件与来源记录不符 {file}")


def collect(root):
    def read(name):
        return json.loads((root / name).read_text(encoding="utf-8"))

    def lines(name):
        return [json.loads(s) for s in (root / name).read_text(encoding="utf-8").splitlines()]

    film = read("../ark-film/index.json")
    landing = read("../ark-landing/report.json")
    verify(root / "trial.mp4", film["video_sha256"])
    for report in (film, landing):
        verify(root / "events.jsonl", report["events_sha256"])
    for folder in ("result", "late"):
        for row in lines(folder + "/records.jsonl"):
            verify(root / folder / row["image"], row["sha256"])
    decisions = [e for e in lines("events.jsonl") if e["event"] == "decision"]
    if len(decisions) != 4:
        raise ValueError("回放需要四个决策")
    steps = []
    for event, clip, step in zip(decisions, film["deployments"], landing["steps"], strict=True):
        trace, response = event["trace"], event["response"]
        choices = event["context"]["choices"]
        operator = choices[response["pick"] - 1]["operator"]
        verify(root / event["image"], trace["image_sha256"])
        if not (
            operator == step["operator"] == clip["operator"]
            and step["observed_tile"] == clip["visual"]["observed_tile"]
            and step["decision"] == event["image"]
        ):
            raise ValueError("录像与截图记录未对齐")
        frames = []
        for phase in PHASES:
            frame = clip["frames"][phase]
            file = "../ark-film/" + frame["file"]
            verify(root / file, frame["sha256"])
            frames.append(dict(file=file, t=frame["pts_ms"] / 1000))
        steps.append(
            dict(
                name=operator,
                decisions=[c["operator"] for c in choices],
                response=response,
                card=CARDS[operator],
                decision=event["image"],
                time=trace["elapsed_ms"],
                fee=trace["cost_micro_cny"],
                target=step["requested_tile"],
                observed=step["observed_tile"],
                matched=step["matched"],
                arrow=clip["visual"]["arrow"]["direction"],
                frames=frames,
                drag=clip["place"]["params"],
                face=clip["face"]["params"],
                residual=step["projection"]["residual_px"],
            )
        )
    return steps


PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>1-7 暴君 · 实机演习回放</title>
<style>
:root{color-scheme:dark;--b:#263440;--soft:#abc0cf;--accent:#83eed2;--gold:#ffbd74}
*{box-sizing:border-box}body{margin:0;background:linear-gradient(149deg,#12212c,transparent 620px),#0b1118;color:#edf4f8;font:15px/1.65 "Segoe UI","Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1480px;margin:auto;padding:24px 4vw 60px}a{color:var(--accent);text-underline-offset:4px;text-decoration-thickness:1px}
a:hover{color:white}nav,.line,.toolbar,.head,.stats{display:flex;gap:14px;align-items:center;flex-wrap:wrap;justify-content:space-between}
nav{font-size:13px;border-bottom:1px solid var(--b);padding-bottom:14px}
nav b,.eyebrow,small,.n{letter-spacing:.09em}nav b,.eyebrow,.good{color:var(--accent)}nav b:before{content:"";display:inline-block;width:24px;height:12px;background:repeating-linear-gradient(115deg,var(--accent) 0 4px,transparent 4px 7px);margin-right:10px}
nav a{text-decoration:none;color:#c5d5df;margin-left:16px}h1,h2,h3,p,figure{margin:0}h1{font-size:clamp(26px,3.1vw,41px);line-height:1.3;letter-spacing:.025em}h1 span{color:var(--accent)}
h2{font-size:23px}h3{font-size:18px}p,figcaption,small{color:var(--soft)}p{margin-top:6px}.head{padding:25px 0 21px}.head p{font-size:14px}.stats{gap:25px}.stats div{border-left:1px solid var(--b);padding-left:15px}.stats b{display:block;font-size:23px;line-height:1.15}.stats small{font-size:12px}
button{font:inherit;color:inherit;border:1px solid #304553;background:#182532;border-radius:7px;cursor:pointer;padding:7px 13px}button:hover{background:#243749}button:focus-visible,a:focus-visible{outline:3px solid var(--gold);outline-offset:2px}button[aria-pressed=true]{background:#183c3c;border-color:var(--accent);color:var(--accent)}
#steps{display:grid;grid-template-columns:repeat(4,1fr);gap:9px;margin-bottom:13px}
#steps button{display:flex;align-items:center;padding:13px 16px;gap:13px;text-align:left}#steps b{font-size:17px}#steps small{margin-left:auto;letter-spacing:0}.n{font:13px monospace;color:var(--soft)}
.layout,.two{display:grid;gap:16px;align-items:start}.layout{grid-template-columns:minmax(0,1fr) minmax(310px,30%)}.two{grid-template-columns:1fr 1fr;align-items:stretch}
.panel{background:#111c26;border:1px solid var(--b);border-radius:12px;overflow:hidden}.padded{padding:19px 21px}.stage{position:relative;aspect-ratio:16/9;background:black}.stage img,.stage video{width:100%;height:100%;object-fit:contain;display:block}.stage [hidden],[hidden]{display:none!important}
.toolbar{padding:12px 13px;gap:6px;justify-content:flex-start}.toolbar button{font-size:14px;padding:7px 11px}.toolbar button:first-child{background:var(--accent);color:#082128;border-color:var(--accent);font-weight:700}
#caption{font-size:13px;padding:0 15px 13px;color:var(--soft)}#caption a{margin-left:auto}
.eyebrow{font-size:12px;font-weight:700}.gold{color:var(--gold)}aside h2{margin-top:4px;font-size:26px}.reason{border-left:2px solid #5e988d;padding-left:12px;margin:13px 0;font-size:15px;color:#e7eef5}
dl{margin:12px 0}dl div{display:flex;gap:5px;justify-content:space-between;border-top:1px solid var(--b);padding:8px 0}dt{color:var(--soft)}dd{margin:0;text-align:right}#comment{font-size:14px}.meta{margin-top:13px;font-size:12px}
.section{margin:36px 0 13px;display:flex;align-items:baseline;gap:12px;flex-wrap:wrap}.section small{letter-spacing:0}
.two img{display:block;width:100%}.analysis img{margin-top:15px;border-radius:6px}.analysis p{font-size:14px}
.end{display:grid;grid-template-columns:1.72fr 1fr;gap:15px}.end .panel{display:flex;flex-direction:column}.end a{display:grid;place-items:center;background:#06090e;flex:1}.end img{width:100%;display:block;object-fit:contain;max-height:410px}
figcaption{font-size:14px;padding:13px 16px}figcaption b{display:block;color:#f5f8fa;font-size:16px}
.links{margin-top:25px;border-top:1px solid var(--b);padding-top:20px;display:flex;gap:12px 24px;flex-wrap:wrap;font-size:14px}
@media(max-width:1020px){.layout{grid-template-columns:1fr}#steps small{display:none}.stats{gap:12px}.stats div{padding-left:10px}}
@media(max-width:680px){main{padding:15px 12px 35px}.two,.end{grid-template-columns:1fr}#steps{grid-template-columns:1fr 1fr}#steps button{padding:8px;gap:7px}#steps b{font-size:15px}.stats b{font-size:18px}nav a{margin:0 10px 0 0}.toolbar button{font-size:13px;padding:7px 9px}.padded{padding:14px}.head{padding:18px 0}.section{margin-top:24px}.line{gap:6px}}
</style></head>
<body><main>
<nav><b>明日方舟　/　多模态 GUI Agent</b><div><a href="#replay">操作回放</a><a href="#audit">误差复盘</a><a href="#end">结算证据</a></div></nav>
<header class="head"><div><h1><span>1-7</span>　暴君 · 实机演习回放</h1>
<p>单次监督式演习。Codex 提供候选并控制节奏，DeepSeek 看图选择，ADB 执行手势。</p></div>
<div class="stats"><div><b>4 次</b><small>成功落地</small></div><div><b class="gold">3 / 4</b><small>落在目标格</small></div><div><b>4 / 4</b><small>箭头符合指令</small></div></div></header>
<div id="replay"><div id="steps" aria-label="选择一次部署"></div>
<div class="layout"><div class="panel">
<div class="stage"><video controls playsinline preload="metadata" src="trial.mp4" id="video" hidden>请使用下方的逐帧查看。</video>
<a id="full" target="_blank" rel="noopener"><img id="photo" src="../ark-film/01-drag.png" alt="山的拖动过程"></a></div>
<div class="toolbar" id="modes"><button id="play">▶ 回放拖动</button><button id="jump">跳至朝向</button></div>
<div id="caption" class="line"><span id="status" aria-live="polite"></span><a href="trial.mp4" target="_blank" rel="noopener">打开原录像 ↗</a></div>
</div>
<aside class="panel padded" aria-live="polite"><div class="line"><span class="eyebrow" id="order"></span><small>deepseek-flash</small></div>
<h2 id="name"></h2><p id="candidates"></p><div class="reason" id="reason"></div>
<dl id="details"></dl><p id="comment"></p>
<p class="meta" id="usage"></p><div class="toolbar" style="padding:12px 0 0"><button id="decision">查看模型输入帧</button><button id="next">下一次 →</button></div></aside>
</div></div>
<p style="font-size:13px">点击部署项播放对应片段。静帧取自录像原始时间戳，点击可查看原图。第二次部署停留在选向界面约 67 秒，可直接跳至朝向。录像在 3 分钟处结束，末段与结算另有截图。</p>
<div class="section" id="audit"><h2>两处值得复核的偏差</h2><small>模型读数与执行效果分开检查</small></div>
<div class="two analysis">
<article class="panel padded"><div class="eyebrow">01　/　费用</div><h3>当前费用读对了，两张卡的标价却读错了</h3>
<p>模型对四个决策画面的当前费用分别报出 18、20、31、32，与截图一致。前两次理由都提到 8 费。人工核对底部卡片，山需要 10 费，能天使需要 13 费。左侧 8 费卡属于桃金娘。这两次余额足够，误读没有导致部署失败。</p>
<a href="027-decision.png" target="_blank" rel="noopener"><img loading="lazy" alt="第一次决策原图，可核对山的费用" src="027-decision.png"></a>
<p><a href="032-decision.png">第二次决策原图 ↗</a>　<a href="../ark-real-digits/index.html">OpenCV 五项读数复核 ↗</a></p>
</article>
<article class="panel padded"><div class="eyebrow gold">02　/　落点</div><h3>煌向右偏了一格，箭头方向仍然正确</h3>
<p>列、行均从 0 开始计数。煌的目标为 (2, 4)，新增生命条对应 (3, 4)。录像与部署后截图的测量相符。拖动与普通视角不同，需要分别标定。当前证据能确认偏移，无法单独确定偏移原因。</p>
<a href="../ark-landing/overlay.png" target="_blank" rel="noopener"><img loading="lazy" alt="落点复核，显示目标与实测位置" src="../ark-landing/overlay.png"></a>
<p><a href="../ark-landing/report.json">落点测量数据 ↗</a>　<a href="../ark-film/overview.jpg">手势关键帧总览 ↗</a></p>
</article></div>
<div class="section" id="end"><h2>录像结束后的两组证据</h2><small>单独采集的静态画面，未拼入录像</small></div>
<div class="end"><figure class="panel"><a href="late/capture-00002.png"><img loading="lazy" alt="演习末段 33/41，耐久 10" src="late/capture-00002.png"></a>
<figcaption><b>末段战斗　33 / 41</b>耐久 10，剩余可部署 4。末两张截图显示当前费用从 59 增至 62。<a href="late/capture-00001.png" style="display:inline;background:none">查看前一张</a></figcaption></figure>
<figure class="panel"><a href="result/capture-00001.png"><img loading="lazy" alt="1-7 暴君行动结束，三个蓝色评级图标" src="result/capture-00001.png"></a>
<figcaption><b>1-7 暴君　三星结算</b>仅保留关卡、结算标题和评级区域。<a href="result/capture-00002.png" style="display:inline;background:none">查看第二张脱敏截图</a></figcaption></figure></div>
<p>结算图可以核对本次演习结果。录像没有覆盖最后一段战斗，无法从录像连续追溯到结算。此次演习有 Codex 监督，不计入 A–F 分组实验，也不能据此推断无人值守通关率。</p>
<footer class="links"><a href="events.jsonl">实机事件日志</a><a href="../ark-film/index.json">录像帧索引</a>
<a href="../ark-real-digits/index.html">数字模板实验</a><a href="../ark-17-reading/summary.json">决策帧读数对照</a><a href="result/recognition.json">结算分类</a><a href="#replay">回到回放 ↑</a></footer>
<noscript>请启用浏览器自带的 JavaScript 切换片段。也可以直接打开原录像或手势关键帧总览。</noscript></main>
<script>
"use strict";
const data=__STEPS__, get=id=>document.getElementById(id), v=get('video'), photo=get('photo');
"""

LOGIC = r"""
const phases=['拖动前','拖动中','悬停','选向','箭头','落地后'];
let index=0, generation=0;
function button(where,text,callback){
  const b=document.createElement('button');b.textContent=text;b.onclick=callback;get(where).appendChild(b);return b;
}
function stamp(seconds){
  const ms=Math.round(seconds*1000);
  return String(Math.floor(ms/60000)).padStart(2,'0')+':'+String(Math.floor(ms/1000)%60).padStart(2,'0')+'.'+String(ms%1000).padStart(3,'0');
}
const steps=data.map((d,i)=>{
  const b=button('steps','',()=>{select(i);play(0)});
  [['span','0'+(i+1),'n'],['b',d.name,''],['small',d.matched?stamp(d.frames[1].t).slice(0,5):'偏右一格',d.matched?'':'gold']].forEach(([tag,s,c])=>{
    const k=document.createElement(tag);k.textContent=s;k.className=c;b.appendChild(k);
  });
  return b;
});
const modes=phases.map((name,i)=>button('modes',name,()=>still(i)));
function mark(which){
  modes.forEach((b,i)=>b.setAttribute('aria-pressed',String(i===which)));
  get('decision').setAttribute('aria-pressed',String(which===-1));
}
function still(i){
  generation++;v.pause();v.hidden=true;get('full').hidden=false;
  const d=data[index],frame=i<0?{file:d.decision}:d.frames[i];
  get('full').href=photo.src=frame.file;
  photo.alt=d.name+' · '+(i<0?'提交模型的截图':phases[i]);
  get('status').textContent=i<0?'决策输入　'+frame.file:'录像截帧　'+stamp(frame.t)+'　·　'+phases[i];
  mark(i);
}
function play(phase){
  const seq=++generation,d=data[index],t=Math.max(0,d.frames[phase].t-(phase===0?0.65:1.05));
  get('full').hidden=true;v.hidden=false;mark(-2);
  const fallback=()=>{
    if(seq!==generation)return;
    still(phase===0?1:4);
    get('status').textContent='播放器不可用，已显示对应录像截帧。';
  };
  if(v.error){fallback();return}
  const seek=()=>{
    if(seq!==generation)return;
    try{
      v.currentTime=t;
      get('status').textContent='录像定位　'+stamp(t)+'　·　'+d.name;
      v.play().catch(()=>{if(seq===generation)get('status').textContent='已定位，请按视频播放键。'});
    }catch(e){fallback()}
  };
  if(v.readyState>=1)seek();else v.addEventListener('loadedmetadata',seek,{once:true});
}
function select(i){
  index=i;
  const d=data[i],r=d.response;
  steps.forEach((b,j)=>b.setAttribute('aria-pressed',String(i===j)));
  get('order').textContent='部署 0'+(i+1)+' / 04';
  get('name').textContent=d.name+'　'+(d.arrow==='right'?'→':'↑');
  get('candidates').textContent='候选　'+d.decisions.join(' / ')+'　·　选择第 '+r.pick+' 项';
  get('reason').textContent='模型原话　“'+r.reason+'”';
  get('details').replaceChildren();
  const xy=a=>'('+a.join(', ')+')';
  const draw=a=>xy(a.slice(0,2))+' → '+xy(a.slice(2,4));
  for(const [k,value,style] of [
    ['决策时读数','费用 '+r.cost+'  /  击杀 '+r.kills,''],
    ['卡面标价',d.card+' 费'+(i<2?' · 理由误读为 8':' '),i<2?'gold':''],
    ['目标 → 实测',xy(d.target)+' → '+xy(d.observed),d.matched?'good':'gold'],
    ['拖动像素',draw(d.drag),''],['选向像素',draw(d.face),'']
  ]){
    const line=document.createElement('div'),key=document.createElement('dt'),val=document.createElement('dd');
    key.textContent=k;val.textContent=value;val.className=style;line.append(key,val);get('details').appendChild(line);
  }
  get('comment').textContent=(d.matched?'原卡消失，新增生命条落在目标格。':'原卡消失，但新增生命条在目标格右侧一格。')+'脚点距实测格心约 '+d.residual.toFixed(1)+' px。';
  get('usage').textContent='决策 '+(d.time/1000).toFixed(3)+' s　·　估算 ¥'+(d.fee/1000000).toFixed(6);
  get('next').textContent=i===3?'回到第一次 ↺':'下一次 →';
}
v.addEventListener('error',()=>{if(!v.hidden)still(1)});
v.addEventListener('timeupdate',()=>{
  if(v.hidden||v.paused||v.seeking)return;
  let k=0;
  data.forEach((d,i)=>{if(v.currentTime>=d.frames[0].t-0.8)k=i});
  if(k!==index)select(k);
  get('status').textContent='原始录像　'+stamp(v.currentTime);
});
get('decision').onclick=()=>still(-1);
get('play').onclick=()=>play(0);
get('jump').onclick=()=>play(4);
get('next').onclick=()=>{select((index+1)%data.length);play(0)};
select(0);still(1);
</script></body></html>
"""


def build(root=ROOT):
    steps = json.dumps(collect(root), ensure_ascii=False, allow_nan=False).replace("<", r"\u003c")
    output = root / "index.html"
    output.write_text((PAGE + LOGIC).replace("__STEPS__", steps), encoding="utf-8")
    return output


if __name__ == "__main__":
    print(build())
