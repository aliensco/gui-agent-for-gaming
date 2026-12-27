"""Offline double annotation. The review page contains neither predictions nor old labels."""

import argparse
import base64
import json
from pathlib import Path

from . import hud_quality as quality
from . import paper_check

FIELDS = quality.FIELDS
VERSION = "hud-independent-read-v1"


def build(destination):
    import cv2

    cases = []
    cv2.setNumThreads(1)
    for row, im in quality.images():
        # Lossless original pixels. The operator sees only the four relevant regions.
        thumbnails = []
        for a, b, x, y in [
            (528, 11, 635, 51),
            (722, 11, 792, 51),
            (1190, 487, 1279, 543),
            (1195, 544, 1279, 580),
        ]:
            crop = im[b:y, a:x]
            ok, blob = cv2.imencode(".png", crop)
            paper_check.need(ok, "原像素裁块编码失败")
            thumbnails.append(base64.b64encode(blob).decode("ascii"))
        cases.append(dict(id=row["sha256"], images=thumbnails))
    cases.sort(key=lambda c: c["id"])
    content = PAGE.replace("__CASES__", json.dumps(cases, separators=(",", ":")))
    destination.write_text(content.replace("__VERSION__", VERSION), encoding="utf-8")
    return len(cases)


def compare(doc, records):
    """Per-field agreement with a second annotation, independent of prior readers."""
    paper_check.need(doc["version"] == VERSION and isinstance(doc["rows"], list), "复标版本不符")
    ref = {r["sha256"]: r for r in records}
    labels = {}
    for r in doc["rows"]:
        key, fields = r["id"], r["values"]
        paper_check.need(key in ref and key not in labels, "存在未知或重复图像")
        paper_check.need(isinstance(fields, list) and len(fields) == len(FIELDS), "缺少栏目")
        paper_check.need(
            all(x is None or type(x) is int and 0 <= x <= 999 for x in fields), "填写值无效"
        )
        labels[key] = dict(zip(FIELDS, fields, strict=True))
    paper_check.need(bool(labels), "未录入完整记录")
    mismatches = []
    counts = {}
    for field in FIELDS:
        valid = same = previous = 0
        for key, reading in labels.items():
            n = reading[field]
            if n is None:
                continue
            valid += 1
            old = int(ref[key][field])
            value = ref[key][field + "_pred"]
            predicted = None if value in ("", None) else int(value)
            same += n == predicted
            previous += n == old
            if n != predicted or n != old:
                mismatches.append(
                    dict(
                        path=ref[key]["path"],
                        field=field,
                        review=n,
                        predicted=predicted,
                        previous=old,
                    )
                )
        counts[field] = dict(
            readable=valid, skipped=len(labels) - valid, agrees_ocr=same, agrees_previous=previous
        )
    return dict(reviewed=len(labels), total=len(ref), fields=counts, mismatches=mismatches)


def score(path):
    rows = paper_check.rows(quality.SAMPLES + "/predictions.csv")
    records = [r for r in rows if r["condition"] == "original"]
    return compare(json.loads(path.read_text(encoding="utf-8-sig")), records)


PAGE = r"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>独立复标 · 战斗读数</title>
<style>
#file[hidden]{display:none!important}*{box-sizing:border-box}body{background:#f2f6f4;color:#15383b;max-width:1040px;margin:0 auto;padding:26px 16px;font:16px/1.7 Arial,"Microsoft YaHei",sans-serif}
header,nav,footer,aside{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:9px}
header{padding-bottom:12px;border-bottom:1px solid #bfd0cc}main{background:white;padding:clamp(10px,3vw,24px);border:1px solid #dce4e0}
h1{margin-bottom:4px;font-size:clamp(24px,3vw,34px)}p{color:#496560;margin:5px 0 16px}
button,input,select{font:inherit;padding:7px 12px;border:1px solid #a9c1be;background:white;color:#174d49;border-radius:4px;min-width:0}
button,select{cursor:pointer}button:hover{background:#d7e8e3}button:focus-visible,input:focus,select:focus{outline:3px solid #e4aa37}
#confirm{color:#fff;background:#11645b}#counter{font-variant-numeric:tabular-nums}
#tiles{display:grid;grid-template-columns:1.45fr 1fr 1.15fr 1.12fr;gap:10px;margin:15px 0 23px}
figure{margin:0;min-width:0;text-align:center}figcaption{display:flex;gap:6px;margin-top:8px}
label{flex:1;min-width:0;font-size:14px}input{width:100%;text-align:center;display:block;font-size:21px;font-weight:bold}
img{height:118px;width:100%;object-fit:contain;image-rendering:pixelated;background:#152933;display:block}
footer{margin-top:20px}small,#status{color:#4d6a65;font-size:14px}#status{min-height:30px;margin-top:13px}#status.error{color:#a23714}
code{font-size:14px;overflow-wrap:anywhere;padding:7px;background:#e6ece7}progress{accent-color:#136858;width:100%;height:10px}
@media(max-width:720px){#tiles{grid-template-columns:1.3fr 1fr}img{height:98px}body{padding:14px}label{font-size:13px}input{font-size:17px;padding:5px}button{font-size:14px}}
</style></head><body><header><b>多模态 GUI Agent　/　视觉复核</b><span id="counter"></span></header>
<h1>从原始像素重新记录五个读数</h1>
<p>四个局部按原像素裁取，画面顺序由图像摘要决定。页面没有预填答案。看不清时填写问号，整张跳过就点「下一张」。</p>
<main><nav><select id="jump" aria-label="选择画面"></select><small id="code"></small></nav><progress value="0" id="bar"></progress>
<form id="form"><div id="tiles">
<figure><img alt="敌人计数"><figcaption><label>已处理<input required></label><label>总数<input required></label></figcaption></figure>
<figure><img alt="耐久读数"><figcaption><label>剩余耐久<input required></label></figcaption></figure>
<figure><img alt="部署资源"><figcaption><label>当前费用<input required></label></figcaption></figure>
<figure><img alt="部署人数"><figcaption><label>剩余部署位<input required></label></figcaption></figure>
</div>
<aside><button type="button" id="prev">← 上一张</button><button type="submit" id="confirm">记录并继续</button><button type="button" id="next">下一张 →</button></aside>
</form><div id="status" role="status">按 Tab 移到下一栏。填写后按回车记录。</div></main>
<footer><div><button id="save">导出已记录的 JSON</button> <button id="load">继续上次记录</button><input type="file" id="file" accept=".json" hidden></div>
<small>页面不联网。关闭前请导出已记录的内容。</small></footer>
<p style="margin-top:22px">用电脑在解压目录复算，可只录部分图像。程序分列与识别器及原标签的一致数，保留有分歧的局号。未填写的画面不计入已记录总数。</p>
<code>python -B -m ark.hud_review --score "你的文件路径.json"</code>
<script id="cases" type="application/json">__CASES__</script>
<script>
"use strict";
const $=id=>document.getElementById(id),data=JSON.parse($("cases").textContent),version="__VERSION__";
let labels=new Map(),at=0;
const fields=[...document.querySelectorAll("form input")];
data.forEach((r,i)=>$("jump").add(new Option("",String(i))));
fields.forEach(x=>{x.autocomplete="off";x.maxLength=3;x.spellcheck=false});
function showStatus(s,error=false){$("status").className=error?"error":"";$("status").textContent=s}
function draw(i){
 at=(i+data.length)%data.length;const r=data[at];
 $("counter").textContent="已记录 "+labels.size+" / "+data.length;
 $("bar").max=data.length;$("bar").value=labels.size;
 $("code").textContent="SHA-256　"+r.id.slice(0,16)+"…";
 for(const [j,opt] of [...$("jump").options].entries())opt.textContent="画面 "+String(j+1).padStart(3,"0")+(labels.has(data[j].id)?"　已记录":"");
 $("jump").selectedIndex=at;
 document.querySelectorAll("img").forEach((im,k)=>im.src="data:image/png;base64,"+r.images[k]);
 const vs=labels.get(r.id);fields.forEach((x,k)=>x.value=vs?(vs[k]??"?"):"")
}
function move(i){draw(i);showStatus("未按「记录并继续」的内容不会导出。")}
$("prev").onclick=()=>move(at-1);$("next").onclick=()=>move(at+1);$("jump").onchange=e=>move(+e.target.value);
$("form").onsubmit=e=>{
 e.preventDefault();const a=fields.map(x=>x.value.trim().replace("？","?"));const bad=a.findIndex(x=>!/^(?:\d{1,3}|\?)$/.test(x));
 if(bad>=0){fields[bad].focus();showStatus("请输入 0 到 999 的整数或问号。",true);return}
 labels.set(data[at].id,a.map(x=>x==="?"?null:Number(x)));
 if(labels.size===data.length){draw(at);showStatus("全部已记录。请导出文件。");return}
 let pos=at;do{pos=(pos+1)%data.length}while(labels.has(data[pos].id));draw(pos);fields[0].focus();showStatus("已记录上一张，现为下一张未记录的画面。")
};
$("save").onclick=()=>{
 if(!labels.size){showStatus("请先记录至少一张。",true);return}
 const content={version,rows:[...labels.entries()].map(([id,values])=>({id,values}))};
 const link=document.createElement("a");link.href=URL.createObjectURL(new Blob([JSON.stringify(content,null,2)],{type:"application/json"}));
 link.download="读数复标-"+labels.size+".json";link.click();setTimeout(()=>URL.revokeObjectURL(link.href),3000)
};
$("load").onclick=()=>$("file").click();$("file").onchange=async e=>{
 const f=e.target.files[0];if(!f)return;
 try{
  const doc=JSON.parse(await f.text());if(doc.version!==version||!Array.isArray(doc.rows)||!doc.rows.length)throw Error();
  const imported=new Map();
  for(const {id,values} of doc.rows){
   if(!data.some(r=>r.id===id)||imported.has(id)||!Array.isArray(values)||values.length!==5||values.some(x=>x!==null&&(!Number.isInteger(x)||x<0||x>999)))throw Error();
   imported.set(id,values);
  }
  if(labels.size&&!confirm("继续导入会替换当前页面记录，确认已经导出当前记录？"))return;
  labels=imported;draw(Math.max(0,data.findIndex(r=>!labels.has(r.id))));showStatus("已导入 "+labels.size+" 张。")
 }catch{showStatus("文件不匹配，当前页面记录未变。",true)}finally{e.target.value=""}
};
draw(0)
</script></body></html>"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--build", type=Path)
    choice.add_argument("--score", type=Path)
    args = parser.parse_args()
    if args.build:
        print(build(args.build))
    else:
        print(json.dumps(score(args.score), ensure_ascii=False, indent=2))
