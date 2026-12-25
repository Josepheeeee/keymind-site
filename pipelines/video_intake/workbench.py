"""离线工作台。网页只打开公开页面、播放本地样本和复制结构化输入。"""
import argparse
import hashlib
import json
import math
import re
import shutil
import tempfile
import time
import wave
from difflib import SequenceMatcher
from collections import defaultdict
from pathlib import Path

from . import browser_import, core, rules, media
from .catalog import table
from .sources import BASE, ROOT, read, save, prepare

TOTAL = {"键盘":819,"轴体":157,"键帽":112}
KEY = core.BV+r"_p[1-9]\d*"


def valid(path):
    if not re.fullmatch("[a-f0-9]{64}[.]wav",path.name) or path.is_symlink():
        return False
    try:
        if not 2000<=core.inspect_wav(path)<=8000:
            return False
        with wave.open(str(path)) as w:
            raw=w.readframes(w.getnframes())
            return (len(raw)==2*w.getnframes()*w.getnchannels() and
                    hashlib.sha256(f"{w.getframerate()}/{w.getnchannels()}/".encode()+raw).hexdigest()==path.stem)
    except (OSError,EOFError,ValueError,wave.Error):
        return False


def inventory(products):
    verified={}
    entries={}
    for folder in [BASE,BASE/"直链",BASE/"浏览器",ROOT]:
        for row in read(folder/"复核索引.json").values():
            for c in row["clips"]:
                binding=c.get("binding")
                if binding:
                    if not binding["start"]<=c["start"]<c["end"]<=binding["end"]:
                        continue
                    refs=[binding]
                elif folder in (BASE,BASE/"浏览器"):
                    continue  # BV 必须对齐分 P 和时间段
                else:
                    refs=row["refs"]
                    if folder==BASE/"直链" and len({r["原表ID"] for r in refs})!=1:
                        continue
                name=c["file"]
                if not re.fullmatch("[a-f0-9]{64}[.]wav",name):
                    continue
                if name not in verified:
                    verified[name]=valid(BASE/"试听"/name)
                if not verified[name]:
                    continue
                for ref in refs:
                    pid=ref.get("原表ID")
                    if pid not in products:
                        continue
                    item=products[pid]
                    config=ref.get("configuration") or ref.get("类型","")
                    mode=ref.get("方式","待核")
                    if item["所属大类"]=="键帽" and not (mode=="上机" and ref.get("工艺") and config):
                        continue
                    token=hashlib.sha256(json.dumps([pid,name,row["key"],c["start"],c["end"],
                                         config,mode,ref.get("工艺",""),ref.get("versionId","")]).encode()).hexdigest()
                    entries[token]=dict(id=pid,file=name,source=row["key"],start=c["start"],end=c["end"],
                                        info=" · ".join([mode,config,ref.get("工艺",""),row.get("license","授权待核")]))
    return entries


def progress(products,entries,accepted):
    counts={k:sum(r["所属大类"]==k for r in products.values()) for k in TOTAL}
    if counts!=TOTAL or len(products)!=1088:
        raise ValueError("目录基线不符，停止计算")
    disk={r["id"] for r in entries.values()}
    confirmed={r["id"] for key,r in entries.items() if key in accepted}
    lines=[]
    print("品类   落盘候选/目录   候选率   距90%   验听同版/目录   核验率   距90%")
    for kind,n in TOTAL.items():
        ids={k for k,r in products.items() if r["所属大类"]==kind}
        a,b=len(ids & disk),len(ids & confirmed)
        goal=math.ceil(n*0.9)
        print(f"{kind}   {a}/{n}   {a/n:.2%}   {max(0,goal-a)}   {b}/{n}   {b/n:.2%}   {max(0,goal-b)}")
        lines.append(dict(品类=kind,目录=n,落盘候选=a,候选率=f"{a/n:.2%}",候选距目标=max(0,goal-a),
                          已核验=b,核验率=f"{b/n:.2%}",距目标=max(0,goal-b)))
    return lines


def video_progress(products):
    """仅计本地音画均通过解码、且有具体型号区间绑定的 B 站视频。"""
    config=rules.load(BASE/"rules.json")["videos"]
    previous=read(ROOT/"视频覆盖率.json").get("视频",{})
    videos={}
    covered=set()
    rejected={}
    for src in (BASE/"cache").glob("BV*_p*/source.mp4"):
        key=src.parent.name
        if not re.fullmatch(KEY,key) or src.is_symlink():
            continue
        try:
            sha=core.digest(src)
            old=previous.get(key,{})
            if sha==old.get("sha256") and old.get("校验版本")==1:
                audio,video=old["音频毫秒"],old["视频毫秒"]
            else:
                with src.open("rb") as stream:
                    if stream.read(8)[4:]!=b"ftyp":
                        raise ValueError("非 MP4 容器")
                video=media.video_duration(src)
                with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
                    audio=media.decode(src,Path(tmp)/"check.wav")
                if abs(audio-video)>1500 or core.digest(src)!=sha:
                    raise ValueError("音画时长不符或校验期间内容变化")
            segments=[]
            for s in config.get(key,{}).get("segments",[]):
                pid=s["原表ID"]
                if pid not in products or s["end"]>min(video,audio):
                    continue
                if products[pid]["所属大类"]=="键帽" and not (s.get("方式")=="上机" and s.get("工艺")):
                    continue
                segments.append(s)
                covered.add(pid)
            videos[key]=dict(sha256=sha,音频毫秒=audio,视频毫秒=video,区间=segments,校验版本=1)
        except (OSError,RuntimeError,ValueError) as exc:
            rejected[key]=str(exc)
    lines=[]
    print("B站本地视频",len(videos),"条，按已核对的型号区间去重")
    for kind,n in [*TOTAL.items(),("全库",len(products))]:
        count=sum(kind=="全库" or products[k]["所属大类"]==kind for k in covered)
        gap=max(0,math.ceil(n*0.8)-count)
        lines.append(f"{kind} {count}/{n} · {count/n:.2%} · 距80%差{gap}款")
        print(lines[-1])
    result=dict(视频=videos,失败=rejected,原表ID=sorted(covered),进度=lines)
    save(ROOT/"视频覆盖率.json",result)
    return lines


def reconcile(payload,products,entries):
    local=read(BASE/"rules.json")
    videos=local.setdefault("videos",{})
    manual=read(ROOT/"手录.json")
    keys=set()
    for row in payload.get("videos",[]):
        key=row["key"]
        if not re.fullmatch(KEY,key) or not row["title"].strip() or key in keys:
            raise ValueError("BV、分P或标题缺失或重复")
        if re.search(r"https?://|cookie|token=",row["title"],re.I):
            raise ValueError("只接受标题文字")
        seconds=row["seconds"]
        if seconds is not None and (type(seconds)!=int or seconds<60):
            raise ValueError("时长需为至少60秒的整数，未知可留空")
        keys.add(key)
        manual[key]=dict(标题=row["title"],时长秒=seconds,UP主="手录待核")
    known=set(manual)|set(browser_import.approved(BASE))|set(read(ROOT/"合集线索.json"))
    grouped=defaultdict(list)
    for values in payload.get("segments",[]):
        key,a,b,pid,mode,config,*extra=values
        if (key not in known or pid not in products or mode not in ("裸按","上机","试轴板带帽")
                or not config.strip() or config.strip() in ("未知","待核") or not str(a).isdigit() or not str(b).isdigit()):
            raise ValueError("区间需含已登记 BV_pN、起止毫秒、已知原表ID、上机或裸按及配置")
        if products[pid]["所属大类"]!="轴体" and mode!="上机":
            raise ValueError("键盘和键帽须为上机配置")
        craft=extra[0] if extra else ""
        if products[pid]["所属大类"]=="键帽" and (not craft or craft in ("未知","待核")):
            raise ValueError("键帽需另填工艺")
        p=products[pid]
        grouped[key].append(dict(start=int(a),end=int(b),原表ID=pid,方式=mode,configuration=config,
                                 versionId="",工艺=craft,品牌=p["品牌/工作室"],型号=p["产品名称"],品类=p["所属大类"]))
    current=rules.load(BASE/"rules.json")["videos"]
    for key,items in grouped.items():
        segments=list(current.get(key,{}).get("segments",[]))
        for seg in items:
            if seg not in segments:
                segments.append(seg)
        segments.sort(key=lambda x:x["start"])
        rules.validate(dict(segments=segments))
        wav=BASE/"cache"/key/"decoded.wav"
        duration=core.inspect_wav(wav) if wav.exists() else None
        if duration and segments[-1]["end"]>duration:
            raise ValueError("分段超过本地媒体长度")
        videos.setdefault(key,{})["segments"]=segments
    approvals=read(ROOT/"人工核验.json")
    for key,answer in payload.get("reviews",{}).items():
        if key not in entries or type(answer)!=bool:
            raise ValueError("复核对象已变化，刷新看板")
        if answer:
            approvals[key]=entries[key]
        else:
            approvals.pop(key,None)
    if grouped:
        save(BASE/"rules.json",local)
    save(ROOT/"手录.json",manual)
    save(ROOT/"人工核验.json",approvals)


def anchors(cues):
    """只取有区分度的长句，时间分散，排除开场和片尾套话。"""
    eligible=[]
    seen=set()
    for c in cues:
        text=re.sub(r"[\W_]+","",c["text"]).casefold()
        t=(c["start"]+c["end"])//2
        if (len(text)>=9 and len(set(text))>=6 and text not in seen and
                c["end"]-c["start"]>=900 and t>5000 and
                (not eligible or t-eligible[-1][0]>=6000)):
            eligible.append((t,text))
            seen.add(text)
    return [eligible[round(i*(len(eligible)-1)/7)] for i in range(8)] if len(eligible)>8 else eligible


def screen_srt(key,seconds,top,height):
    """固定单行硬字幕的辅助时间轴。逐帧比较字形，只对变化后的代表帧识字。"""
    import cv2
    import numpy as np
    from rapidocr_onnxruntime import RapidOCR
    if not re.fullmatch(KEY,key) or not 1<=seconds<=1800 or not 0<=top<top+height<=480:
        raise ValueError("需合法缓存键、时长及 480p 字幕带")
    src=BASE/"cache"/key/"source.mp4"
    detector=RapidOCR(intra_op_num_threads=2,inter_op_num_threads=1)
    cv2.setNumThreads(1)
    spans=[]
    prev=None
    tick=0
    for off in range(0,seconds,30):
        raw=media.run("-ss",str(off),"-i",src,"-t",str(min(30,seconds-off)),"-an","-vf",
                      f"fps=10,scale=852:480,crop=852:{height}:0:{top},format=gray",
                      "-pix_fmt","gray","-f","rawvideo","pipe:1")
        for frame in np.frombuffer(raw,np.uint8).reshape(-1,height,852):
            # 白字且近邻有黑描边，排除大块白底。
            mask=(frame>192)&(cv2.erode(frame,np.ones((9,9),np.uint8))<65)
            similar=prev is not None and np.count_nonzero(mask^prev)<0.55*max(1,np.count_nonzero(prev))
            if not similar:
                spans.append([tick,tick+100,frame.copy()])
                prev=mask
            else:
                spans[-1][1]=tick+100
                if tick-spans[-1][0]==200:
                    spans[-1][2]=frame.copy()
            tick+=100
    items=[]
    for start,end,frame in spans:
        if end-start<300:
            continue
        mask=(frame>192)&(cv2.erode(frame,np.ones((9,9),np.uint8))<65)
        cols=np.where(mask.sum(0)>4)[0]
        if len(cols)<30:
            continue
        crop=frame[:,max(0,cols[0]-4):cols[-1]+5]
        items.append((start,end,cv2.cvtColor(crop,cv2.COLOR_GRAY2BGR)))
    if not items:
        raise ValueError("没有检测到稳定的单行硬字幕")
    results,_=detector.text_rec([x[2] for x in items],False)
    def stamp(ms):
        return f"{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}"
    lines=[]
    records=[]
    for (a,e,_),(txt,conf,*_) in zip(items,results):
        if conf<.65 or len(txt.strip())<2:
            continue
        records.append(dict(start=a,end=e,text=txt,confidence=float(conf)))
        lines.append(f"{len(lines)+1}\n{stamp(a)} --> {stamp(e)}\n{txt}\n")
    text="\n".join(lines)
    core.parse(text)
    folder=ROOT/"ocr_aux"
    folder.mkdir(exist_ok=True)
    (folder/(key+".ocr_aux.srt")).write_text(text,"utf-8-sig")
    save(folder/(key+".json"),dict(source="ocr_aux",stepMs=100,segments=records))
    print("画面字幕辅助轴",len(lines),"条，非原始 SRT")


def match_frames(path,cues,ocr):
    import cv2
    evidence=[]
    samples=anchors(cues)
    cap=cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened():
            raise ValueError("无法读取视频")
        fps=cap.get(cv2.CAP_PROP_FPS)
        if fps>0 and cap.get(cv2.CAP_PROP_FRAME_COUNT)*1000/fps+100<cues[-1]["end"]:
            return []
        for index,(ms,text) in enumerate(samples):
            if len(evidence)+len(samples)-index<4:
                break
            if not cap.set(cv2.CAP_PROP_POS_MSEC,ms):
                continue
            ok,frame=cap.read()
            if not ok:
                continue
            band=cv2.resize(frame,(960,540))[364:540]
            for _,line,confidence in ocr(band,use_cls=False)[0] or []:
                norm=re.sub(r"[\W_]+","",line).casefold()
                if confidence>=0.78 and (text in norm or SequenceMatcher(None,text,norm).ratio()>=0.85):
                    evidence.append(dict(ms=ms,画面=line,字幕匹配词=text))
                    break
            if len(evidence)>=4 and evidence[-1]["ms"]-evidence[0]["ms"]>=20000:
                break
    finally:
        cap.release()
    return evidence


def pair_exports(inbox,keys,stable=None):
    """仅处理明确指定的目标与同期导出的 UUID 视频，拒绝多对一及一对多。"""
    allowed=browser_import.approved(BASE)
    if not set(keys)<=set(allowed):
        raise ValueError("目标不在 BV 分 P 白名单")
    mapping=read(BASE/"浏览器映射.json")
    sources={}
    for f in inbox.glob("*.srt"):
        if f.is_symlink() or "ocr_aux" in f.name or "asr_aux" in f.name or f.stat().st_size>5_000_000:
            continue
        try:
            key=browser_import.identity(f.stem,allowed)
            if key not in keys or (stable is not None and f.name not in stable):
                continue
            cues=core.parse(f.read_text("utf-8-sig"))
        except (OSError,ValueError):
            continue
        sources.setdefault(key,{})[core.digest(f)]=(f,cues)
    sources={k:next(iter(v.values())) for k,v in sources.items() if len(v)==1}
    if not sources:
        return
    log=read(ROOT/"画面匹配.json")
    hits=defaultdict(list)
    ocr=None
    for src in inbox.glob("*.mp4"):
        if (src.is_symlink() or src.name in mapping or not 0<src.stat().st_size<=500*1024**2
                or (stable is not None and src.name not in stable)
                or not re.fullmatch(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}",src.stem)):
            continue
        digest=None
        for key,(srt,cues) in sources.items():
            if abs(src.stat().st_mtime-srt.stat().st_mtime)>1800 or len(anchors(cues))<5:
                continue
            digest=digest or core.digest(src)
            fingerprint="v2_"+digest+"_"+core.digest(srt)
            if fingerprint not in log:
                if ocr is None:
                    from rapidocr_onnxruntime import RapidOCR
                    ocr=RapidOCR(intra_op_num_threads=2,inter_op_num_threads=1)
                try:
                    found=match_frames(src,cues,ocr)
                except (OSError,ValueError,RuntimeError) as exc:
                    print(src.name,"画面核验失败",exc)
                    continue
                log[fingerprint]=dict(key=key,视频=src.name,匹配=found)
                save(ROOT/"画面匹配.json",log)
            found=log[fingerprint]["匹配"]
            if len(found)>=4 and found[-1]["ms"]-found[0]["ms"]>=20000:
                hits[src.name].append(key)
    for name,matched in hits.items():
        if len(matched)==1 and sum(matched[0] in ks for ks in hits.values())==1:
            mapping[name]=matched[0]
            print("字幕画面唯一匹配",name,matched[0])
    if hits:
        save(BASE/"浏览器映射.json",mapping)


def import_files(inbox,selected=None):
    from .__main__ import main as process
    from .collect import auxiliary
    from .align import Vad
    allowed=browser_import.approved(BASE)
    mappings=read(BASE/"浏览器映射.json")
    registered=set(read_list(BASE/"浏览器已导入.json"))
    report={}
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        for src in sorted(inbox.iterdir(),key=lambda p:p.suffix.lower()):
            if selected is not None and src.name not in selected:
                continue
            if ("ocr_aux" in src.name or src.suffix.lower() not in browser_import.AUDIO|{".mp4",".srt"} or
                    not (re.search(core.BV,src.stem) or src.name in mappings) or src.is_symlink() or not src.is_file()):
                continue
            try:
                key=mappings.get(src.name) or browser_import.identity(src.stem,allowed)
                if re.search(core.BV,src.stem) and key!=browser_import.identity(src.stem,allowed):
                    raise ValueError("文件名与人工映射冲突")
                if key not in allowed or not 0<src.stat().st_size<=500*1024**2:
                    raise ValueError("不在白名单或超过体积限制")
                if src.suffix.lower()==".mp4" and key in registered:
                    stored=BASE/"cache"/key/"source.mp4"
                    if stored.is_file() and core.digest(stored)==core.digest(src):
                        report[src.name]="同内容去重"
                        continue
                copy=Path(tmp)/src.name
                shutil.copyfile(src,copy)
                if browser_import.digest(src)!=browser_import.digest(copy):
                    raise ValueError("下载尚未结束")
                report[src.name]=browser_import.ingest(copy,BASE,allowed,mappings)
                registered.add(key)
                save(BASE/"浏览器已导入.json",sorted(registered))
            except (ValueError,RuntimeError,OSError) as exc:
                report[src.name]=str(exc)
    print(report)
    save(ROOT/"归档结果.json",report)
    if registered:
        vad=Vad(ROOT/"vad/silero_vad/data/silero_vad.onnx")
        for key in registered:
            if key not in allowed:
                continue
            folder=BASE/"cache"/key
            src=next((folder/x for x in ["audio.bin","source.mp4"] if (folder/x).exists()),None)
            if src:
                aux=BASE/"asr_aux"/(key+".json")
                if aux.exists() and read(aux).get("mediaHash")==core.digest(src):
                    continue
                cached=folder/"decoded.wav"
                if aux.exists() and cached.exists() and read(aux).get("wavHash")==core.digest(cached):
                    state=read(folder/"state.json").get("audio",{})
                    sig=hashlib.sha256(json.dumps([core.digest(src),1]).encode()).hexdigest()
                    if state.get("status")=="ok" and state.get("sig")==sig:
                        save(aux,dict(read(aux),mediaHash=core.digest(src)))
                        continue
                with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
                    wav=Path(tmp)/"audio.wav"
                    duration=media.decode(src,wav)
                    if not aux.exists() or read(aux).get("wavHash"):
                        auxiliary(vad,wav,key,duration)
                        save(aux,dict(read(aux),mediaHash=core.digest(src)))
        process(["--browser"])


def read_list(path):
    return json.loads(path.read_text("utf-8-sig")) if path.exists() else []


def suggestions():
    """列出可验听的时间窗，绝不根据相邻字幕自动绑定。"""
    result={}
    for folder in (BASE,BASE/"浏览器"):
        for key,row in read(folder/"复核索引.json").items():
            if not re.fullmatch(KEY,key):
                continue
            cues=row.get("cues",[])
            spans=[]
            for clip in row["clips"]:
                if clip.get("binding") or not re.fullmatch("[a-f0-9]{64}[.]wav",clip["file"]):
                    continue
                context=[c["text"] for c in cues if c["end"]<=clip["start"]][-3:]
                spans.append([clip["start"],clip["end"]," / ".join(context),clip["file"]])
            if not row["clips"]:
                for prev,nxt in zip(cues,cues[1:]):
                    if nxt["start"]-prev["end"]>=3500:
                        spans.append([prev["end"],nxt["start"],prev["text"],""])
            result[key]=spans
    return result


def dashboard(paste=False,inbox=None):
    ROOT.mkdir(parents=True,exist_ok=True)
    products={x["原表ID"]:x for x in table(BASE/"商品采集","01")}
    leads=read(ROOT/"合集线索.json")
    entries=inventory(products)
    if paste:
        from tkinter import Tk
        app=Tk()
        app.withdraw()
        try:
            reconcile(json.loads(app.clipboard_get()),products,entries)
        finally:
            app.destroy()
    manual=read(ROOT/"手录.json")
    allowed=set(read_list(BASE/"浏览器分P.json"))
    updated=allowed|set(leads)|set(manual)
    if updated!=allowed:
        save(BASE/"浏览器分P.json",sorted(updated))
    if inbox:
        import_files(inbox)
        entries=inventory(products)
    reviews=read(ROOT/"人工核验.json")
    lines=progress(products,entries,reviews)
    save(ROOT/"覆盖率.json",lines)
    save(ROOT/"有效切片.json",entries)
    videos={**leads,**manual}
    for key,v in read(BASE/"复核索引.json").items():
        videos.setdefault(key,dict(标题="回归 · "+v["refs"][0].get("标题",key)))
    for key,v in read(BASE/"平台/B站检索/待导出.json").items():
        videos.setdefault(key.removeprefix("bili_"),v)
    models={pid:[p["所属大类"],p["品牌/工作室"],p["产品名称"]] for pid,p in products.items()}
    data=dict(models=models,stats=lines,videoStats=video_progress(products),
              entries=entries,accepted=list(reviews),spans=suggestions(),
              videos=[[k,v["标题"],v.get("UP主",""),v.get("待核型号",[]),v.get("时长秒"),
                       (BASE/"cache"/k/"decoded.wav").exists()] for k,v in videos.items() if re.fullmatch(KEY,k)])
    page=HTML.replace("/*DATA*/",json.dumps(data,ensure_ascii=False).replace("<",r"\u003c"))
    (BASE/"采音工作台.html").write_text(page,"utf8")


def watch(inbox,seconds,targets=()):
    """只监听白名单和明确指定的字幕画面匹配目标。"""
    dashboard()
    done=read(ROOT/"已接收.json")
    failed={}
    previous={}
    prior={}
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        current={}
        if targets:
            marks={f.name:(f.stat().st_size,f.stat().st_mtime_ns) for f in inbox.iterdir()
                   if f.suffix.lower() in (".srt",".mp4") and not f.is_symlink() and f.is_file()}
            stable={n for n,v in marks.items() if prior.get(n)==v}
            if stable:
                pair_exports(inbox,targets,stable)
            prior=marks
        mappings=read(BASE/"浏览器映射.json")
        allowed=browser_import.approved(BASE)
        for src in inbox.iterdir():
            if src.suffix.lower() not in browser_import.AUDIO|{".mp4",".srt"} or src.is_symlink():
                continue
            try:
                key=mappings.get(src.name) or browser_import.identity(src.stem,allowed)
                stat=src.stat()
                if key in allowed and src.is_file() and 0<stat.st_size<=500*1024**2:
                    current[src.name]=[key,stat.st_size,stat.st_mtime_ns]
            except (ValueError,OSError):
                continue
        ready={n for n,v in current.items() if previous.get(n)==v and done.get(n)!=v and failed.get(n)!=v}
        if ready:
            import_files(inbox,ready)
            report=read(ROOT/"归档结果.json")
            for n in ready:
                if report.get(n) in ("已导入","同内容去重","已归档"):
                    done[n]=current[n]
                else:
                    # 同次监听不重复尝试损坏文件。
                    failed[n]=current[n]
            save(ROOT/"已接收.json",done)
            dashboard()
        previous=current
        time.sleep(min(5,max(0,end-time.monotonic())))


def main():
    prepare()
    p=argparse.ArgumentParser()
    p.add_argument("--paste",action="store_true")
    p.add_argument("--from-dir",type=Path)
    p.add_argument("--watch",type=int,metavar="SECONDS")
    p.add_argument("--pair-bv",nargs="+",default=[],metavar="BV号_pN")
    p.add_argument("--screen-srt",nargs=4,metavar=("KEY","SECONDS","TOP","HEIGHT"))
    a=p.parse_args()
    if a.screen_srt:
        screen_srt(a.screen_srt[0],*map(int,a.screen_srt[1:]))
    if a.pair_bv and (not a.from_dir or not all(re.fullmatch(KEY,k) for k in a.pair_bv)):
        p.error("--pair-bv 需提供 --from-dir 和明确分 P")
    if a.watch is not None:
        if a.paste or not a.from_dir or not 6<=a.watch<=43200:
            p.error("--watch 需指定 --from-dir 和 6 至 43200 秒，不能同时回填")
        return watch(a.from_dir,a.watch,a.pair_bv)
    if a.pair_bv:
        pair_exports(a.from_dir,a.pair_bv)
    dashboard(a.paste,a.from_dir)


HTML = r"""<!doctype html><html lang="zh"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';script-src 'unsafe-inline';style-src 'unsafe-inline';media-src 'self' file:">
<title>KeyMind · 采音工作台</title>
<style>
body{font:15px/1.65 system-ui;background:#f3f6f8;color:#162f39;max-width:1200px;margin:28px auto;padding:0 18px}
section,details,article{background:white;padding:15px 20px;margin:12px 0;border-radius:12px}
header,nav{display:flex;gap:12px;flex-wrap:wrap}article{flex:1;min-width:210px;border-top:4px solid #008477}
h2,h1{margin:6px 0}strong{font-size:22px}summary{cursor:pointer;font-weight:600}
button,a,input,select{font:inherit;padding:5px 10px;border-radius:6px;border:1px solid #c2d5dd;margin:3px}
a,button{display:inline-block;color:#006555;cursor:pointer;background:#f1fcfa;text-decoration:none}
button:hover,a:hover{background:#d6f5ec}textarea{width:98%;padding:8px;min-height:72px}
code{display:block;overflow-wrap:anywhere;background:#143847;color:white;padding:10px;border-radius:6px}
.row{border-top:1px solid #edf1f4;padding:8px 0}small{color:#526971}audio{width:255px;height:32px;vertical-align:middle}
nav{position:sticky;top:0;background:#f3f6f8;z-index:2}#msg{color:#a14313}
</style>
<h1>KeyMind · B 站视频覆盖</h1><section id="videoStats"></section>
<h2>独立声音验收</h2><div id="status"></div><header id="stats"></header>
<nav><a href="#leads">优先合集</a><a href="#brands">按品牌搜</a><a href="#listen">验听</a><a href="#edit">回填与导入</a></nav>
<section id="edit"><h2>回填与导入</h2>
只操作已获准保存的内容。遇验证暂停。单款选音轨，合集选最低可用 360p，字幕保留原时间轴。多 P 文件名加 _pN。<br>
① 粘贴新视频，每行 BV号或带 p 参数的页面地址、标题、时长秒或分:秒，列间用 Tab 或竖线。已有线索无需重复登记。
<textarea id="raw" placeholder="BV号_p1 | 标题 | 12:34"></textarea>
② 核对画面或字幕后可批量补充区间。同一视频用多行，按毫秒填写。键帽加填工艺。不会用标题推算时间。
<textarea id="seg" placeholder="BV号_p1 | 开始毫秒 | 结束毫秒 | KM0932 | 上机 | FOX Leaf 60 搭配 Sakurios"></textarea>
<button id="copy">复制回填和验听结果</button><span id="msg"></span>
③ 在仓库 PowerShell 运行下方命令。带回填时在末尾加 --paste，随后刷新本页。只复制匹配的下载文件，保留下载目录原件。
<code>python -B -X utf8 -m pipelines.video_intake.workbench --from-dir "$HOME/Downloads"</code>
<button id="cmd">复制仅导入命令</button><button id="pasteCmd">复制带回填命令</button> <small>先将命令粘入终端，复制回填后再按回车。</small>
</section>
<section id="leads"><h2>合集、品牌与回归入口</h2>
先核出场顺序与分 P。型号提示只供定位，不作绑定。<div id="list"></div></section>
<section id="brands"><h2>按品牌搜</h2><input id="filter" placeholder="筛品牌、型号、KM 编号"><div id="groups"></div></section>
<section id="listen"><h2>本地验听</h2>仅在确认具体型号、配置和纯净键声后勾选。验听不会核准授权或发布。
<select id="choice"></select><div id="sounds"></div></section>
<script>
const D=/*DATA*/, el=id=>document.getElementById(id), reviews={};
function add(parent,tag,text,cls){let e=document.createElement(tag);e.textContent=text||'';if(cls)e.className=cls;parent.append(e);return e}
function link(parent,title,url){let a=add(parent,'a',title);a.href=url;a.target='_blank';a.rel='noopener noreferrer'}
function search(parent,label,term){link(parent,label,'https://search.bilibili.com/all?keyword='+encodeURIComponent(term))}
for(const line of D.videoStats)add(el('videoStats'),'div',line);
el('status').textContent=D.stats.some(x=>x.距目标>0)?'未达 90% · 落盘候选不计为已核验':'声音核验达到目标，仍需另核参数、照片及授权';
for(const x of D.stats){let e=add(el('stats'),'article',x.品类+' · 落盘候选 '+x.落盘候选+'/'+x.目录+' · '+x.候选率);
add(e,'div','候选距目标 '+x.候选距目标+' 款');add(e,'strong','已核 '+x.已核验+' / '+x.目录+' · '+x.核验率);add(e,'div','核验距目标 '+x.距目标+' 款')}
for(const [i,[key,title,author,ids,sec,cached]] of D.videos.entries()){
let [bv,p]=key.split('_p'),row=add(el('list'),'div','','row');
link(row,(cached?'已解码 ':'打开 ')+key,'https://www.bilibili.com/video/'+bv+'/?p='+p);
add(row,'span',title+' · '+author+' · '+(sec?sec+'秒':'时长待核'));
if(author&&!['待核','手录待核'].includes(author))search(row,'查同 UP',author+' 键盘 轴体 打字音');
let btn=add(row,'button','填入分段');btn.onclick=()=>{el('seg').value+=(el('seg').value.trim()?'\n':'')+key+' | ';el('seg').focus()};
if(ids.length)add(row,'div',ids.map(id=>id+' '+D.models[id][2]).join(' · '));
if(D.spans[key]?.length){let box=add(row,'details');add(box,'summary',D.spans[key].length+' 个未绑定片段或字幕空窗');
for(let [a,b,context,file] of D.spans[key]){let line=add(box,'div','','row');
if(file){let audio=add(line,'audio');audio.src='./试听/'+file;audio.preload='none';audio.controls=true}
let btn=add(line,'button',a+'–'+b+' ms');btn.onclick=()=>{el('seg').value+=(el('seg').value.trim()?'\n':'')+key+' | '+a+' | '+b+' | ';el('seg').focus()};
add(line,'span',context||'无字幕，须核对指位')}}}
const accepted=new Set(D.accepted.map(k=>D.entries[k]?.id)),disk=new Set(Object.values(D.entries).map(x=>x.id));
function render(){let g={},target=el('groups');target.replaceChildren();
for(const [id,[kind,brand,name]] of Object.entries(D.models)){
 if(accepted.has(id)||![id,kind,brand,name].join(' ').toLowerCase().includes(el('filter').value.toLowerCase()))continue;
 (g[kind+' '+brand]??=[]).push([id,name,kind,brand])}
for(const [label,rows] of Object.entries(g).sort((a,b)=>b[1].length-a[1].length)){
let d=add(target,'details'),s=add(d,'summary',label+' · '+rows.length+' 款待核');
let brand=rows[0][3].split(/[（(]/)[0].trim();
search(s,'搜全系对比',brand+' '+rows[0][2]+' 全系 打字音 横评 合集');search(s,'搜官方',brand+' 官方 打字音');
for(const [id,name] of rows){let row=add(d,'div',id+' '+name+(disk.has(id)?' · 已有待验听候选 ':''),'row');
search(row,'搜单款',brand+' '+name.split(/[（(/]/)[0]+' 打字音')}}}
render();el('filter').oninput=render;
for(const id of [...disk].sort())add(el('choice'),'option',id+' '+D.models[id].join(' ')).value=id;
function listen(){let t=el('sounds');t.replaceChildren();
for(const [token,x] of Object.entries(D.entries)){if(x.id!==el('choice').value)continue;
let row=add(t,'div','','row'),a=add(row,'audio');a.controls=true;a.preload='none';a.src='./试听/'+x.file;
let c=add(row,'input');c.type='checkbox';c.checked=reviews[token]??D.accepted.includes(token);c.onchange=()=>reviews[token]=c.checked;
add(row,'span','同版且纯净 · '+x.start+'–'+x.end+' ms');add(row,'div',x.info);add(row,'small',x.source)}}
listen();el('choice').onchange=listen;
function rows(id){return el(id).value.trim().split(/\r?\n/).filter(Boolean).map(s=>s.split(/\t|\|/).map(x=>x.trim()))}
async function put(text){try{await navigator.clipboard.writeText(text)}catch{let t=add(document.body,'textarea',text);t.select();if(!document.execCommand('copy'))throw Error('请手动复制页尾内容');t.remove()}}
el('cmd').onclick=()=>put(document.querySelector('code').textContent);
el('pasteCmd').onclick=()=>put(document.querySelector('code').textContent+' --paste');
el('copy').onclick=async()=>{try{
let videos=rows('raw').map(parts=>{let [src,title,time]=parts,ids=src.match(/BV[A-Za-z0-9]{10}/g)||[],marks=[...src.matchAll(/(?:_p|[?&]p=)(\d+)/g)];
if(ids.length!==1||marks.length>1||!title||parts.length>3||time&&!/^\d+(:[0-5]\d){0,2}$/.test(time))throw Error('检查 BV、标题和时长');
return {key:ids[0]+'_p'+(marks[0]?.[1]||1),title,seconds:time?time.split(':').reduce((a,b)=>60*a+Number(b),0):null}});
await put(JSON.stringify({videos,segments:rows('seg'),reviews}));el('msg').textContent='已复制，在终端执行带 --paste 的命令。'
}catch(e){el('msg').textContent=e.message}}
</script></html>"""

if __name__=="__main__":
    main()


