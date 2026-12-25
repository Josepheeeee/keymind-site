"""只读本地证据，维护一份验听台账、一份覆盖报告及其离线视图。"""
import hashlib
import json
import re
from collections import Counter
from .align import original as align_path

from . import core
from .catalog import table
from .planning import KEY, read


def ticket(row,clip):
    # 音轨、时间或配置改变后旧决定不得自动套用。
    evidence=[row["key"],row["media"]["mediaHash"],clip["file"],
              clip["start"],clip["end"],clip["binding"]]
    return hashlib.sha256(json.dumps(evidence,sort_keys=True).encode()).hexdigest()


def decisions(rows,changes):
    if not isinstance(changes,dict):
        raise ValueError("验听决定应为对象")
    targets={ticket(row,c):c for row in rows.values() for c in row["clips"]}
    if any(k not in targets or v not in ("待核","验听通过","拒收") for k,v in changes.items()):
        raise ValueError("配置、片段或决定有误，请刷新验听工作台")
    for key,value in changes.items():
        targets[key]["review"]=value


def overview(base,rows):
    catalog={r["原表ID"]:r["所属大类"] for r in table(base/"商品采集","01")}
    by_video=set()
    selected=set()
    heard=set()
    result=Counter()
    paired=set()
    for key,row in rows.items():
        if row.get("error"):
            result["异常"]+=1
            continue
        if re.fullmatch(KEY,key):
            result["B站音轨"]+=1
            if row["media"].get("video") and not (base/"cache"/key/"source.mp4").is_file():
                result["视频原件缺失"]+=1
                continue
            if row["media"].get("video"):
                result["本地视频"]+=1
                by_video.update(s["原表ID"] for s in row["segments"] if not s.get("依据"))
                if row["cues"]:
                    paired.add(align_path(base,key))
                    result["视频配对原字幕"]+=1
                    result["原字幕句数"]+=len(row["cues"])
                elif row["aux"]:
                    result["辅助稿"]+=1
                    result["辅助语段"]+=len(row["aux"])
                elif not row["speechMs"]:
                    result["未检测到人声"]+=1
                else:
                    result[row.get("speechStatus","有检测信号待核")]+=1
        for clip in row["clips"]:
            if not (base/"试听"/clip["file"]).is_file():
                result["WAV缺失"]+=1
                continue
            pid=clip["binding"]["原表ID"]
            selected.add(pid)
            if clip.get("review")=="验听通过":
                heard.add(pid)
            result["B站精选" if re.fullmatch(KEY,key) else "直链精选"]+=1
    subs=set()
    for path in (base/"视频补采/字幕").glob("*.srt"):
        if not re.fullmatch(core.BV+r"(?:_p[1-9]\d*)?",path.stem):
            continue
        try:
            if core.parse(path.read_text("utf-8-sig")):
                subs.add(path)
        except ValueError:
            result["原字幕时间轴异常"]+=1
    result["原字幕文件"]=len(subs)
    result["未配视频原字幕"]=len(subs-paired)
    report={"计数":dict(result),"覆盖":{}}
    for kind in ("键盘","轴体","键帽","全库"):
        ids={pid for pid,k in catalog.items() if kind=="全库" or k==kind}
        report["覆盖"][kind]=dict(目录=len(ids),视频区间=len(ids & by_video),
            视频覆盖率=f"{len(ids & by_video)/max(1,len(ids)):.2%}",
            距视频八成=max(0,(len(ids)*8+9)//10-len(ids & by_video)),
            精选候选=len(ids & selected),验听通过=len(ids & heard))
    return report


def timeline(rows):
    for key,row in rows.items():
        if row.get("error"):
            continue
        for field,kind in (("clips","试听"),("segments","型号区间"),("cues","原字幕"),
                           ("aux","asr_aux 待核"),("ocr","ocr_aux 待核")):
            for entry in row.get(field,[]):
                start=entry["start"]
                ref=entry.get("binding",entry)
                config=ref.get("configuration") or json.dumps(
                    {k:entry[k] for k in ("tags","params","conflicts","unverified","confidence") if entry.get(k)},
                    ensure_ascii=False)
                url=row["url"]
                if re.fullmatch(KEY,key):
                    url+="&t="+str(start//1000)
                yield [key,start,entry["end"],kind,ref.get("原表ID",""),entry.get("review","待核"),
                       entry.get("text",ref.get("型号","")),config,entry["file"] if field=="clips" else "",
                       ref.get("方式",""),url,row["title"],ticket(row,entry) if field=="clips" else "",
                       bool(row["media"].get("video"))]


def dashboard(base,changes=None):
    ledger=base/"主验听.json"
    rows=read(ledger,{})
    if not rows:
        raise ValueError("请先运行 slice")
    if changes:
        decisions(rows,read(changes,None))
        core.save(ledger,rows)
    stats=overview(base,rows)
    core.save(base/"主覆盖率.json",stats)
    def encode(value):
        return json.dumps(value,ensure_ascii=False).replace("<",r"\u003c")
    page=HTML.replace("__STATS__",encode(stats)).replace("__DATA__",encode(list(timeline(rows))))
    (base/"验听工作台.html").write_text(page,"utf8")
    print(json.dumps(stats,ensure_ascii=False,indent=2))


HTML="""<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>KeyMind · 精选验听</title>
<style>body{margin:auto;padding:20px;max-width:1220px;font:15px/1.6 system-ui;color:#162c36;background:#f3f6f8}
section{display:flex;gap:18px;flex-wrap:wrap}video{width:min(100%,480px);background:black}aside{flex:1;min-width:270px}
button,input,select{font:inherit;border:1px solid #b5c9cf;border-radius:6px;background:white;padding:5px 10px}button,a{cursor:pointer;color:#00665d}
table{width:100%;background:white;border-collapse:collapse}td,th{padding:7px;text-align:left;border-bottom:1px solid #dde6e8;overflow-wrap:anywhere}
nav{position:sticky;top:0;background:#f3f6f8;padding:10px 0}#details{overflow-wrap:anywhere}tr:hover{background:#def4ee}</style>
<h2>KeyMind · 精选验听与时间轴复核</h2><p id="totals"></p>
<section><video id="player" controls preload="none"></video><aside><b id="chosen">选择下方时间段查看本地原视频</b>
<p id="details">时间以本地文件为准。站外链接按整秒跳转。标题建议和辅助转写均待核实。</p>
<audio id="sound" controls hidden></audio><p><a id="link" target="_blank" rel="noreferrer"></a></p><select id="decision" hidden><option>待核</option><option>验听通过</option><option>拒收</option></select>
<button id="export">导出验听决定</button></aside></section>
<nav><input id="query" placeholder="BV、原表ID、轴名、原句"><select id="kind"><option value="">全部证据</option></select>
<button id="prev">上一页</button> <button id="next">下一页</button> <span id="stat"></span></nav>
<table><thead><tr><th>本地定位</th><th>视频 / 证据</th><th>归属</th><th>内容</th></tr></thead><tbody id="items"></tbody></table>
<script>const data=__DATA__,el=id=>document.getElementById(id),v=el('player'),s=el('sound');
const stats=__STATS__,changes={};
el('totals').textContent=Object.entries(stats.计数).map(([k,v])=>k+' '+v).join(' · ')+' ｜ 视频覆盖率 '+stats.覆盖.全库.视频覆盖率;
el('export').onclick=()=>{
 const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(changes)],{type:'application/json'}));
 a.download='验听决定.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)
};
let page=0,end=0;
function stamp(x){return Math.floor(x/60000)+':'+(x%60000/1000).toFixed(3).padStart(6,'0')}
function show(r){
 const decision=el('decision');decision.hidden=!r[12];decision.value=r[5];
 decision.onchange=()=>{changes[r[12]]=r[5]=decision.value;draw()};
 s.pause();v.pause();end=r[2]/1000;v.hidden=!r[13];if(r[13])v.src='cache/'+r[0]+'/source.mp4#t='+r[1]/1000+','+end;
v.onloadedmetadata=()=>{v.currentTime=r[1]/1000};s.hidden=!r[8];if(r[8])s.src='试听/'+r[8];
el('chosen').textContent=r[0]+' · '+stamp(r[1])+' – '+stamp(r[2]);el('details').textContent=r[11]+' '+r.slice(3,10).join(' ');
el('link').href=r[10].startsWith('https://')?r[10]:'#';el('link').textContent='打开原始来源';window.scrollTo(0,0)}
v.ontimeupdate=()=>{if(v.currentTime>=end)v.pause()};s.onplay=()=>v.pause();v.onplay=()=>s.pause();
for(const k of new Set(data.map(r=>r[3])))el('kind').add(new Option(k,k));
function draw(){let rows=data.filter(r=>(!el('kind').value||el('kind').value===r[3])&&r.join(' ').toLowerCase().includes(el('query').value.toLowerCase()));
page=Math.max(0,Math.min(page,Math.ceil(rows.length/50)-1));el('stat').textContent=rows.length+' 条 · 第 '+(page+1)+' 页';
el('items').replaceChildren();for(const r of rows.slice(page*50,page*50+50)){let tr=el('items').insertRow(),btn=document.createElement('button');
btn.textContent=stamp(r[1]);btn.onclick=()=>show(r);tr.insertCell().append(btn);
for(const x of [r[0]+' '+r[3],r[4]+' '+r[5],r[6]||r[7]||r[8]])tr.insertCell().textContent=x}}
el('prev').onclick=()=>{page--;draw()};el('next').onclick=()=>{page++;draw()};
el('query').oninput=el('kind').onchange=()=>{page=0;draw()};draw()</script></html>"""
