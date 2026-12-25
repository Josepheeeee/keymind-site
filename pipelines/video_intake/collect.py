"""python -m pipelines.video_intake.collect --limit 10"""
import argparse
import hashlib
import re
import time
from collections import Counter

from . import core, media, evidence
from .align import Vad, identify
from .catalog import table
from .sources import BASE, ROOT, FREE, discover, fetch, read, recording, shop, save, prepare


def candidates(products):
    # 限定整品牌和具体型号。通用短词和代次不明的轴名只走显式规则。
    rules={}
    for pid,p in products.items():
        if p["所属大类"]!="键盘":
            continue
        for brand in re.findall(r"[a-zA-Z][a-zA-Z0-9]{2,}",p["品牌/工作室"]):
            names=[re.escape(n) for n in p["产品名称"].split(" / ")
                   if re.fullmatch(r"[a-zA-Z0-9+ -]{2,40}",n) and re.search(r"\d",n)]
            if names:
                rules.setdefault(pid,[]).append(re.escape(brand)+" (?:"+"|".join(names)+")")
    return {pid:r"\b(?:"+"|".join(parts)+r")\b(?! (?:pro|max|mini|he|plus|v\d+)\b)"
            for pid,parts in rules.items()}


def auxiliary(vad,wav,key,duration):
    target=BASE/"asr_aux"/(key+".json")
    target.parent.mkdir(parents=True,exist_ok=True)
    digest=hashlib.sha256(wav.read_bytes()).hexdigest()
    if target.exists():
        data=read(target)
        if data.get("wavHash")!=digest:
            raise ValueError("已有其他辅助轴或原音轨已变化，不覆盖")
    else:
        data=vad.detect(wav,duration)
        save(target,dict(data,wavHash=digest))
    return core.asr_intervals(target,duration)


def process(item,refs,vad,folder):
    src=fetch(item["url"],True)
    key="preview_"+src.stem
    wav=src.with_suffix(".wav")
    duration=media.decode(src,wav)
    if "seconds" in item and abs(item["seconds"]*1000-duration)>500:
        raise ValueError("播放器与文件时长不符")
    blocked=auxiliary(vad,wav,key,duration)
    qc={}
    clips=core.cut(wav,[],folder,blocked=blocked,second=True,standalone=True,diagnostics=qc)
    return dict(**item,key=key,refs=refs,duration=duration,blocked=blocked,clips=clips,
                audioQC=qc,source=src.relative_to(BASE).as_posix(),
                sha256=hashlib.sha256(src.read_bytes()).hexdigest(),授权状态="待核",验听="待人工验听")


def report(rows,products,initial):
    queue=[]
    ids=set()
    for row in rows.values():
        for ref in row["refs"]:
            pid=ref["原表ID"]
            p=products[pid]
            for clip in row["clips"]:
                ids.add(pid)
                queue.append(dict(**ref,品类=p["所属大类"],品牌=p["品牌/工作室"],型号=p["产品名称"],
                                  细分=p["细分品类"],来源=row["page"],录音=row["key"],作者=row["author"],
                                  页面许可=row["license"],授权状态="待核",验听="待核",键位="待核",
                                  start=clip["start"],end=clip["end"],file=clip["file"]))
    save(ROOT/"待验听.json",queue)
    save(ROOT/"参数和静态图.json",dict(evidence.index(BASE,ids)))
    before=set(read(ROOT/"基线.json")["files"])
    unique={r["file"] for r in queue}
    stats=dict(音轨=len(rows),有片段=sum(bool(x["clips"]) for x in rows.values()),
               区间=sum(len(x["clips"]) for x in rows.values()),去重=len(unique),
               相对基线新增=len(unique-before),本次新增=len(unique-initial),
               候选型号=sorted(ids),分类=Counter(products[k]["所属大类"] for k in ids))
    save(ROOT/"统计.json",stats)
    print(stats,flush=True)


def main():
    prepare()
    parser=argparse.ArgumentParser()
    parser.add_argument("--limit",type=int,default=10,choices=range(1,11))
    parser.add_argument("--search",action="append",default=[])
    parser.add_argument("--aux",help="给已有 cache/<key>/decoded.wav 生成辅助人声避让轴")
    parser.add_argument("--retry",action="store_true",help="重试失败条目，仍遵守主机暂停")
    args=parser.parse_args()
    ROOT.mkdir(parents=True,exist_ok=True)
    vad=Vad(ROOT/"vad/silero_vad/data/silero_vad.onnx")
    from .workbench import dashboard
    if args.aux:
        if not re.fullmatch(r"[\w-]+",args.aux):
            parser.error("缓存键无效")
        wav=BASE/"cache"/args.aux/"decoded.wav"
        print(auxiliary(vad,wav,args.aux,core.inspect_wav(wav)))
        dashboard()
        return
    folder=BASE/"试听"
    folder.mkdir(exist_ok=True)
    initial={p.name for p in folder.glob("*.wav")}
    if not (ROOT/"基线.json").exists():
        save(ROOT/"基线.json",dict(files=sorted(initial)))
    started=time.monotonic()
    products={r["原表ID"]:r for r in table(BASE/"商品采集","01")}
    rules=candidates(products)
    from .align import RULES
    rules.update(RULES)
    data=discover(args.search)
    rows=read(ROOT/"复核索引.json")
    errors=read(ROOT/"失败.json")
    try:
        data.update({"shop_"+x["title"]:x for x in shop()})
    except (OSError,ValueError) as e:
        errors["shop"]=str(e)
    try:
        data["789627"]=recording(FREE+"/people/Sadiquecat/sounds/789627/")
    except (OSError,ValueError) as e:
        errors["789627"]=str(e)
    jobs=[]
    for key,x in data.items():
        if "url" not in x or "NonCommercial" in x["license"]:
            continue
        refs=[r for r in identify(x,rules) if r["原表ID"] in products]
        if key in rows and any(not (folder/c["file"]).is_file() for c in rows[key]["clips"]):
            del rows[key]
        if refs and key not in rows and (args.retry or key not in errors):
            jobs.append((key,x,refs))
    for key,x,refs in jobs[:args.limit]:
        try:
            row=process(x,refs,vad,folder)
            rows[key]=row
            errors.pop(key,None)
            save(ROOT/"复核索引.json",rows)
            print(key,row["duration"],len(row["clips"]),flush=True)
        except (OSError,ValueError) as e:
            errors[key]=str(e)
            print(key,str(e),flush=True)
        save(ROOT/"失败.json",errors)
    report(rows,products,initial)
    print("本批秒数",round(time.monotonic()-started,2),"剩余",max(0,len(jobs)-args.limit))
    dashboard()


if __name__=="__main__":
    main()

