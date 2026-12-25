"""从已入库媒体构建单一验听台账。只有全局排名入选后才写 WAV。"""
import re

from . import align, bili_search, catalog, core, evidence, media, rules
from .planning import KEY, read, url_for


def title_binding(title,products,duration,intervals):
    """严格的单款试音候选。标题不证明零售版本。"""
    if (not bili_search.SOUND_ONLY.search(title) or bili_search.TALK.search(title)
            or sum(b-a for a,b in intervals)>min(1000,duration*.01)):
        return []
    product=bili_search.unique_model(title,products)
    if not product or product["品类"]=="键帽":
        return []
    # 仅接受一个有明确轴名的配置，不能从声学形态猜配置。
    parts=re.split(r"[|｜，,。/、+【】()（）\s]+",title)
    axes=[s for s in parts if re.fullmatch(r".{1,18}轴(?:[vV]\d+)?",s)
          and s not in {"机械轴","静音轴","线性轴","段落轴","换轴"}]
    bare="裸按" in title
    installed=bool(re.search("上机|打字|试打",title))
    if len(axes)!=1 or title.count("轴")!=1 or bare==installed or (bare and product["品类"]!="轴体"):
        return []
    return [dict(product,start=0,end=duration,方式="裸按" if bare else "上机",
                 configuration=title,versionId="",依据="标题唯一候选，待人工核实")]


def bindings(rule,products,duration,title,intervals,direct_refs):
    segments=rule.get("segments",[])
    if not segments and not rule.get("collection") and not rule.get("unmatched") and len(rule.get("原表ID",[]))<=1:
        if direct_refs:
            ids={r["原表ID"] for r in direct_refs}
            configs={(r.get("versionId"),r.get("configuration")) for r in direct_refs
                     if r.get("versionId") and r.get("configuration")}
            if len(ids)==len(configs)==1:
                ref=next(r for r in direct_refs if (r.get("versionId"),r.get("configuration")) in configs)
                if ref["品类"]=="键盘" or re.search("上机|装机|裸按",ref["configuration"]):
                    segments=[dict(ref,start=0,end=duration,
                                   方式="裸按" if "裸按" in ref["configuration"] else "上机",依据="官方试听配置")]
        elif not rule.get("frameReason"):
            segments=title_binding(title,products,duration,intervals)
            if segments and rule.get("原表ID") and segments[0]["原表ID"] not in rule["原表ID"]:
                return []
    rules.validate({"segments":segments})
    for s in segments:
        pid=s["原表ID"]
        if (pid not in products or s["end"]>duration or not s.get("configuration","").strip()
                or s.get("方式") not in {"上机","裸按","试轴板带帽"}):
            raise ValueError("绑定缺型号、配置、方式或时间越界")
        kind=products[pid]["品类"]
        if kind!="轴体" and s["方式"]!="上机":
            raise ValueError("非轴体须核实上机方式")
        if kind=="键帽" and not s.get("工艺"):
            raise ValueError("键帽缺工艺")
    return segments


def ocr_notes(base,key,info,rule):
    root=base/"采音/ocr_aux"
    cards=root/(key+".cards.json")
    begin=rule.get("cardStartMs")
    if begin is not None and not cards.exists():
        if not rule.get("collection") or not info.get("video"):
            raise ValueError("仅明确标注的合集可做参数卡 OCR")
        align.card_index(base,key,begin,info["video"])
    for f in (root/(key+".json"),cards):
        data=read(f,{})
        if data.get("视频摘要") and data["视频摘要"]!=info.get("videoHash"):
            raise ValueError("OCR 来源变更")
        for cue in data.get("segments",[]):
            if 0<=cue["start"]<cue["end"]<=info["audio"]:
                yield dict(cue,source="ocr_aux",file=f.name)


def process(base,key,products,config,title="",direct=None,asr=False,previous=None):
    folder=base/"cache"/key
    info=media.cached_tracks(folder)
    duration=info["audio"]
    wav=folder/"decoded.wav"
    cues=align.timeline(base,key,min(info.get("video",duration),duration))
    intervals=align.voice(base,key,wav,info["wavHash"],duration)
    rule=config["videos"].get(key,{})
    refs=direct["refs"] if direct else []
    notes=[] if cues or direct else align.speech_notes(base,key,wav,intervals,asr)
    row=dict(key=key,title=title,url=direct["url"].split("?")[0] if direct else url_for(key),
             media=info,refs=refs,clips=[],segments=[],speechMs=sum(b-a for a,b in intervals),
             cues=core.extract(cues,config),aux=[dict(c,source="asr_aux") for c in core.extract(notes,config)],
             ocr=list(ocr_notes(base,key,info,rule)))
    if not cues and not direct:
        note=read(base/"asr_aux"/(key+".notes.json"),{})
        if notes:
            row["speechStatus"]="asr_aux"
        elif not intervals:
            row["speechStatus"]="未检出人声"
        elif not any(z-a>=480 for a,z in intervals):
            row["speechStatus"]="信号不足480毫秒"
        elif note.get("mask")==core.digest(base/"asr_aux"/(key+".json")):
            row["speechStatus"]="辅助稿主题证据不足"
        else:
            row["speechStatus"]="待离线识别"
    segments=bindings(rule,products,duration,title,intervals,refs)
    row["segments"]=segments
    if not segments:
        row["reason"]="待绑定型号、方式和配置区间"
        return row
    blocked=intervals+[tuple(pair) for pair in rule.get("blocked",[])]
    threshold=int(rule.get("threshold",60))
    standalone=bool(direct and not direct["video"])
    signature=[info["wavHash"],cues,blocked,segments,threshold,standalone,1]
    import hashlib, json
    row["signature"]=hashlib.sha256(json.dumps(signature,sort_keys=True).encode()).hexdigest()
    if previous and previous.get("signature")==row["signature"]:
        row["windows"]=previous["windows"]
    else:
        row["windows"]=core.scan(wav,cues,blocked,True,threshold,segments,standalone=standalone)
    if not row["windows"]:
        row["reason"]="无合格敲击窗"
    return row


def run(base,asr=False):
    align.migrate_aux(base)
    cfg=rules.load(base/"rules.json")
    products={p["原表ID"]:dict(原表ID=p["原表ID"],品牌=p["品牌/工作室"],型号=p["产品名称"],品类=p["所属大类"])
              for p in catalog.table(base/"商品采集","01")}
    linked=catalog.links(base/"商品采集",cfg["hosts"])
    root=base/"采音"
    titles={**read(root/"合集线索.json",{}),**read(root/"手录.json",{}),
            **read(root/"bdown/结果.json",{}),**read(root/"bdown/字幕预查.json",{})}
    registered=set(read(base/"浏览器已导入.json",[]))
    registered.update(k for k in cfg["videos"] if (base/"cache"/k/"source.mp4").exists())
    jobs={k:None for k in sorted(registered) if re.fullmatch(KEY,k)}
    jobs.update({k:v for k,v in linked.items() if any(
        (base/"cache"/k/name).is_file() for name in ("audio.bin","source.mp4"))})
    output=base/"主验听.json"
    from .workbench import ticket
    last=read(output,{})
    decisions={ticket(row,c):c["review"] for row in last.values()
               for c in row["clips"] if c.get("review")}
    rows={}
    for key,direct in jobs.items():
        try:
            rows[key]=process(base,key,products,cfg,titles.get(key,{}).get("标题",""),
                              direct,asr,last.get(key))
        except (ValueError, OSError, RuntimeError) as exc:
            rows[key]=dict(key=key,reason=str(exc),error=True,clips=[],segments=[])
            print(key,"留待复核",exc)
    candidates=((k,c) for k,row in rows.items() for c in row.get("windows",[]))
    for key,clip in core.choose(candidates):
        core.materialize(base/"cache"/key/"decoded.wav",base/"试听",clip)
        reviewed=decisions.get(ticket(rows[key],clip),"待核")
        rows[key]["clips"].append(dict(clip,review=reviewed))
    ids={s["原表ID"] for row in rows.values() for s in row["segments"]}
    records=evidence.index(base,ids)
    for row in rows.values():
        row["static"]=evidence.summary(records,row["segments"])
    core.save(output,rows)
    print("已检查来源",len(rows),"入选",sum(len(row["clips"]) for row in rows.values()),
          "异常",sum(bool(r.get("error")) for r in rows.values()))
