"""Replay actual decisions and their immediate evidence from the sealed event streams."""

import argparse
import json
from pathlib import Path

from . import study
from .pilot import must
from .transfer_report import sha

ROOT = Path("runs/action-walk")
SETS = ("formal28", "round2c", "fixed6", "guide9", "repair3", "edge3", "lanes3")
# Keep compressed observation and feedback pairs for a small number of worked examples.
EXAMPLES = {
    ("fixed6", "fixed-22-1"),
    ("round2c", "base-A"),
    ("round2c", "test-F2"),
    ("round2c", "test-E3"),
    ("guide9", "guide-22-3"),
    ("repair3", "repair-24-1"),
    ("guide9", "guide-31-1"),
    ("guide9", "guide-31-3"),
    ("edge3", "edge-24-1"),
    ("lanes3", "lane-31-1"),
}
NAMES = dict(spatial="空间", resource="费用", opening="开局规划", single="单角色")
DIR = dict(up="上", down="下", right="右", left="左")


def decode(action):
    if not action:
        return "暂不执行"
    if action["type"] != "deploy":
        return "等待"
    x, y = action["tile"]
    return f"{action['operator']}  ({x}, {y})  向{DIR[action['direction']]}"


def chain(e, obs, part):
    """Stop at the next decision, never attach the next tool response to a stale action."""
    tr = e.get("trace", {})
    action = e.get("action")
    fixed = e["event"] == "fixed_step"
    roles = []
    for key, entry in tr.get("roles", {}).items():
        answer = entry.get("answer") or {}
        if answer.get("reason"):
            roles.append([NAMES.get(key, key), answer["reason"]])
    if fixed:
        roles = [["固定顺序", f"只等待预登记的第 {e['step'] + 1} 步。不能自由替换人选或位置。"]]
    elif tr.get("group") == "A" and not tr.get("calls"):
        roles = [["开局规划", "使用本局先前返回的计划，本帧没有再次请求模型。"]]
    cards = [c["name"] for c in obs.get("state", {}).get("cards", []) if c["available"]]
    start = obs["t_ms"]
    response = e["t_ms"]
    goal = dict(
        image=e["image"],
        start=start,
        at=response,
        hud=obs.get("hud"),
        cards=cards,
        ms=tr.get("elapsed_ms"),
        calls=tr.get("calls", 0),
        roles=roles,
        action=decode(action),
        reserve=((tr.get("roles", {}).get("resource") or {}).get("answer") or {}).get("reserve"),
        operations=[],
        status="等待",
        ok=False,
        stop="",
        pre=None,
        selector=None,
        feedback=None,
        after=None,
    )
    if action and action["type"] == "deploy":
        goal["status"] = "未执行"
    for r in part:
        kind = r["event"]
        if kind == "frame":
            if r["image"].endswith("-pre-drop.png"):
                goal["pre"] = r["image"]
            if r["image"].endswith("-selector.png"):
                goal["selector"] = r["image"]
        if kind == "stale":
            goal["status"] = "旧指令作废"
        if kind == "input_stop":
            goal["stop"] = str(r.get("reason", "停止派发"))[:155]
        if kind == "dispatch" and r["kind"] == "swipe":
            goal["operations"].append([r["t_ms"], *r["params"]])
            goal["status"] = "已派发，未确认"
        if kind == "geometry":
            goal["error"] = r["offset_px"]
        if kind == "receipt":
            goal.update(feedback=r["image"], after=r["after"], receipt=r["t_ms"], ok=r["ok"])
            goal["status"] = "已确认" if r["ok"] else "回执未通过"
    return goal


def steps(events):
    obs = {}
    cuts = []
    for i, e in enumerate(events):
        if e["event"] in ("observation", "fixed_step"):
            obs[e["image"]] = e
        if e["event"] in ("decision", "fixed_step"):
            cuts.append(i)
    for idx, i in enumerate(cuts):
        current = events[i]
        j = cuts[idx + 1] if idx + 1 < len(cuts) else len(events)
        yield chain(current, obs.get(current["image"], current), events[i + 1 : j])


def collect():
    records = []
    for group in SETS:
        root = Path("runs") / group
        study_doc = study._unlock(root / "study.json")
        for slot in study_doc["slots"]:
            folder = root / "runs" / slot
            data = study._read(folder / "result.json")
            log = folder / "events.jsonl"
            must(sha(log) == data["events_sha256"], "局内日志不一致")
            events = study._timeline(log)
            frames = {e["image"]: e["sha256"] for e in events if e["event"] == "frame"}
            items = list(steps(events))
            must(sum(i["ok"] for i in items) == data["confirmed"], f"确认数不一致 {group}/{slot}")
            must(
                sum(len(i["operations"]) > 0 for i in items) == data["actions"],
                f"派发数不一致 {group}/{slot}",
            )
            for item in items:
                for key in ["image", "pre", "selector", "feedback"]:
                    name = item.get(key)
                    if not name:
                        continue
                    must(
                        name in frames and Path(name).name == name and name.endswith(".png"),
                        "帧名异常",
                    )
                    if group == "formal28" and slot == "E1-E1":
                        must(int(name.split("-")[0]) < 34, "跳过隐私画面")
                    must(sha(folder / name) == frames[name], "图片摘要不符")
            calls = sum(i["calls"] for i in items)
            must(calls <= data["calls"], "模型调用量不符")
            records.append(
                dict(
                    group=group,
                    slot=slot,
                    stage=data["stage"],
                    title=data["group"],
                    outcome=data["outcome"],
                    stars=data.get("stars"),
                    calls=data["calls"],
                    actions=data["actions"],
                    confirmed=data["confirmed"],
                    digest=data["events_sha256"],
                    example=(group, slot) in EXAMPLES,
                    items=items,
                    stop=next(
                        (
                            str(e.get("reason", ""))[:155]
                            for e in events
                            if e["event"] == "input_stop"
                        ),
                        "",
                    ),
                )
            )
    must(len(records) == 80, "不完整的批次")
    return dict(records=records, compact=False)


def render(doc):
    payload = json.dumps(doc, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return HTML.replace("__DATA__", payload.replace("<", r"\u003c").replace("&", r"\u0026"))


def run():
    data = collect()
    ROOT.mkdir(exist_ok=True, parents=True)
    (ROOT / "index.html").write_text(render(data), encoding="utf-8")
    print("episodes", len(data["records"]), "steps", sum(len(r["items"]) for r in data["records"]))


HTML = r"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>从观察到回执 · 明日方舟</title>
<style>
*{box-sizing:border-box}body{margin:0;color:#153746;background:#f1f5f6;font:15px/1.6 "Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}a{color:#006d68;text-underline-offset:4px}header{background:#112f3e;color:white}header>div,main{max-width:1450px;margin:auto;padding:16px 3vw}header>div,nav,.top,.row{display:flex;align-items:center;gap:12px;flex-wrap:wrap}header a{color:#bcf4e3}header b{margin-right:auto}.top{justify-content:space-between}h1{font-size:clamp(22px,2.4vw,32px);line-height:1.35;margin:12px 0}h2{font-size:20px;line-height:1.4;margin:0 0 6px}h3{font-size:16px;margin:9px 0;color:#006962}small,.hint{font-size:13px;color:#516c78}select,button{font:inherit;border:1px solid #acbdc4;background:white;border-radius:6px;color:#123442;max-width:100%;padding:7px 12px}button{cursor:pointer}button:disabled{opacity:.42;cursor:default}button:focus-visible,select:focus-visible{outline:3px solid #d78922}button:hover:enabled{border-color:#008076;color:#006962}nav{margin:6px 0 12px}nav #stats{margin-left:auto}#rail{display:flex;gap:6px;overflow-x:auto;padding:4px 3px 12px}#rail button{flex:none;padding:7px 12px;text-align:left;line-height:1.6;font-size:14px}#rail button[aria-pressed=true]{background:#0b5d5a;color:#fff;border-color:#0b5d5a}#rail button[aria-pressed=true] small{color:#dcfaf1}#rail small{display:block}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}.box{background:#fff;border:1px solid #dbe5e8;border-radius:12px;overflow:hidden;padding:15px;min-width:0}figure{margin:0}.panel{padding:0 0 10px}.panel h3,.panel figcaption{padding:0 14px}.panel h3{display:flex;align-items:center;justify-content:space-between}img{width:100%;aspect-ratio:16/9;object-fit:contain;display:block;background:#102e3a}figcaption{margin-top:7px}.line{background:#ebf4f3;padding:10px 14px;border-left:3px solid #008479;margin:10px 0;overflow-wrap:anywhere}.warn{color:#824100;background:#fff2df;padding:5px 12px;border-radius:5px}.good{color:#026052;background:#d9f4e7;padding:5px 12px;border-radius:5px}.more{display:flex;flex-wrap:wrap;gap:10px;font-size:13px;margin:6px 0 14px}.summary{display:flex;align-items:center;gap:12px;margin:2px 0 10px}.empty{height:150px;display:grid;place-items:center;background:#e8f0f3;padding:20px}.small{font-size:13px;color:#395868}.grid+.grid{margin-top:14px}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:14px/1.6 Consolas,'Microsoft YaHei',sans-serif}footer{margin-top:16px;font-size:13px;color:#506572;overflow-wrap:anywhere}.chip{padding:3px 8px;border-radius:3px;background:#d9ebe9;font-size:13px}#notes{margin:2px 0 12px}p{margin:7px 0} [hidden]{display:none!important}@media(max-width:780px){.grid{grid-template-columns:1fr}nav #stats{margin:0}button,select{font-size:14px}.top{gap:4px}header>div{font-size:13px}.summary{flex-wrap:wrap}}@media print{body{background:white}header,nav,#rail{display:none}.box{break-inside:avoid}.grid{display:grid;grid-template-columns:1fr 1fr}}
</style>
<header><div><b>明日方舟　 /　 决策与工具回执</b><a href="../comparison/index.html">逐局对照</a><a href="../skill-pairs/index.html">同帧复问</a></div></header>
<main><div class="top"><h1 id="title"></h1><label>选择演习　<select id="pick"></select></label></div>
<nav><button id="prev">← 上一步</button><button id="next">下一步 →</button><button id="focus">跳到示例改判</button><span id="stats"></span></nav>
<div id="notes" class="hint"></div><div id="rail"></div><div id="detail" aria-live="polite"></div><footer id="foot"></footer></main>
<script type="application/json" id="timeline">__DATA__</script>
<script>
const data=JSON.parse(document.getElementById('timeline').textContent), $=id=>document.getElementById(id), rows=data.records;
const cohorts={formal28:"首轮",round2c:"第二轮",fixed6:"脚本",guide9:"攻略",repair3:"复测",edge3:"选向复测",lanes3:"三路复测"};
const txt=(tag,v,cls)=>{let n=document.createElement(tag);n.textContent=v;if(cls)n.className=cls;return n};
const link=(v,url)=>{let a=txt("a",v);a.href=url;a.target="_blank";a.rel="noopener";return a};
const sec=t=>t==null?"—":(t/1000).toFixed(2)+" 秒";
const labels={win:"通关",loss:"失败",interrupted:"中断"};
const hud=h=>h?["费用 "+(h.cost??"—"),"余位 "+(h.slots??"—"),"耐久 "+(h.life??"—"),"进度 "+(h.kills??"—")+"/"+(h.total??"—")].join("　"):"没有可用读数";
let idx=0,pos=0;
rows.forEach((r,i)=>$("pick").add(new Option(cohorts[r.group]+" · "+r.stage+" · "+r.slot+(data.compact&&r.example?"　有图":""),i)));
function load(){
 const [digest,p]=location.hash.slice(1).split("/"); idx=rows.findIndex(r=>r.digest.slice(0,16)===digest);
 if(idx<0)idx=rows.findIndex(r=>r.slot==="repair-24-1");
 if(idx<0)idx=0;
 pos=Math.max(0,Math.min(rows[idx].items.length-1,Number(p)||0));if(!Number.isInteger(pos))pos=0;
 paint();
}
function go(k,p){location.hash=rows[k].digest.slice(0,16)+"/"+p}
function paint(){
 const r=rows[idx], base="../"+r.group+"/runs/"+r.slot+"/", t=r.items[pos], d=$("detail");
 const image=name=>{if(!name||data.compact&&!r.example)return "";return base+(data.compact?name.replace(/\.png$/,'.webp'):name)};
 const frame=(label,file,v)=>{let box=txt("figure","","box panel"),title=txt("h3",label);title.append(txt("small",file||""));box.append(title);
 if(image(file)){let a=link("",image(file)),img=new Image();img.alt=label;img.src=image(file);a.append(img);box.append(a)}
 else box.append(txt("div",file?"缩略版只保留指定案例配图，完整包可看本帧。":"本步骤未取得落地回执。","empty"));
 box.append(txt("figcaption",v,"small"));return box};
 $("pick").value=String(idx); $("title").textContent=r.stage+"　"+r.slot+"　"+labels[r.outcome]+(r.stars?" "+"★".repeat(r.stars):"");
 $("stats").textContent="全局 "+r.calls+" 次模型请求　·　"+r.actions+" 次派发　·　"+r.confirmed+" 次确认";
 $("notes").textContent="时间从本次记录起点算起。横排展示原始决策或固定脚本检查，含等待、作废和未确认。模型理由按原答复展示，可能与实际画面冲突。"+(data.compact?" 此版仅示例局有压缩配图。":" 点击图片查看原始画面。");
 $("prev").disabled=pos<=0;$("next").disabled=pos>=r.items.length-1;
 const rail=$("rail");rail.replaceChildren();let selected;
 r.items.forEach((x,i)=>{let b=txt("button",(i+1)+"　"+x.action.split("  ")[0]);b.append(txt("small",sec(x.at)+" · "+x.status));b.setAttribute("aria-pressed",i===pos?"true":"false");if(i===pos)selected=b;b.onclick=()=>go(idx,i);rail.append(b)});
 if(selected)rail.scrollLeft=Math.max(0,selected.offsetLeft-rail.offsetLeft-rail.clientWidth*.35);
 d.replaceChildren();$("foot").replaceChildren(link("查看完整事件日志 ↗",base+"events.jsonl"),document.createTextNode("　 SHA-256　"+r.digest));
 if(r.stop)$("foot").append(txt("p","本局停止派发的记录　"+r.stop,"warn"));
 if(!t){d.append(txt("p","未记录可复原的决策步骤，请查阅本局原始事件。"));return}
 const bar=txt("div","","summary");bar.append(txt("h2","第 "+(pos+1)+" 步　"+t.action),txt("span",t.status,t.ok?"good":"warn"),txt("small","观察 "+sec(t.start)+"　决定 "+sec(t.at)+(t.receipt?"　回执 "+sec(t.receipt):"")));d.append(bar);
 let a=txt("div","","grid");a.append(frame("决策输入",t.image,hud(t.hud)),frame(t.feedback?"操作反馈":t.selector?"选向画面":"执行前复拍",t.feedback||t.selector||t.pre,t.feedback?hud(t.after):"没有可核验的落地计数"));d.append(a);
 let bottom=txt("div","","grid"),left=txt("section","","box"),right=txt("section","","box");left.append(txt("h3","从画面到决定"),txt("p","可用候选　"+(t.cards.join("、")||"无记录"),"small"));
 t.roles.forEach(x=>left.append(txt("div",x[0]+"　"+x[1],"line")));
 if(t.reserve!=null)left.append(txt("p","费用角色建议预留 "+t.reserve+" 费。","small"));
 left.append(txt("small","本步模型请求 "+t.calls+" 次"+(t.ms?"，耗时 "+(t.ms/1000).toFixed(2)+" 秒。":"。")));
 right.append(txt("h3","从指令到回执"));
 if(!t.operations.length)right.append(txt("p",t.status==="旧指令作废"?"执行前复拍未通过，当前建议已丢弃。":"本步骤没有发送部署手势。"));
 t.operations.forEach(([ms,x,y,u,v,len],i)=>right.append(txt("div",sec(ms)+"　"+(i===0?"放置":i===1?"选向":"补发选向")+"　("+x+", "+y+") → ("+u+", "+v+")　"+len+" ms","line")));
 if(t.error!=null)right.append(txt("p","选向框中心与触控终点相距 "+Number(t.error).toFixed(2)+" px。","small"));
 if(t.stop)right.append(txt("p","停止派发　"+t.stop,"warn"));
 let refs=txt("div","","more");
 if(!data.compact){for(const [v,n] of [["观察帧",t.image],["复拍",t.pre],["选向",t.selector],["回执",t.feedback]])if(n)refs.append(link(v+" ↗",base+n))}
 right.append(refs);bottom.append(left,right);d.append(bottom);
}
$("pick").onchange=e=>go(Number(e.target.value),0);
$("prev").onclick=()=>go(idx,pos-1);$("next").onclick=()=>go(idx,pos+1);
$("focus").onclick=()=>{const i=rows.findIndex(r=>r.slot==="guide-22-3");if(i>=0)go(i,Math.max(0,rows[i].items.findIndex(t=>t.image==="043-view.png")))};
window.addEventListener("hashchange",load);
window.addEventListener("keydown",e=>{if(e.target.tagName==="SELECT")return;if(e.key==="ArrowLeft"&&pos>0)go(idx,pos-1);if(e.key==="ArrowRight"&&pos+1<rows[idx].items.length)go(idx,pos+1)});
load();
</script></html>"""


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    run()
