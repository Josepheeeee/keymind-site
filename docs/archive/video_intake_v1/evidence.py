"""按原表和渠道选项关联证据。静态线索不自动升级为同版实拍。"""
import re
from collections import defaultdict
from urllib.parse import urlsplit

from .catalog import table


def source_id(path):
    match = re.search(r"_+(S[0-9a-fA-F]+)$", path.stem)
    return match[1] if match else ""


def index(base, ids):
    folder = base/"商品采集"
    records = defaultdict(lambda: {"photos": [], "params": []})
    if not ids:
        return records
    for path in (base/"视频补采/商品参考图").glob("*/*"):
        pid = path.name.split("_")[0]
        if pid not in ids or path.suffix.lower() not in {".jpg",".jpeg",".png",".webp"}:
            continue
        with path.open("rb") as f:
            header = f.read(12)
        if header.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")) or header[8:] == b"WEBP":
            records[pid]["photos"].append(dict(file=path.relative_to(base).as_posix(),
                                               来源ID=source_id(path), 类型="本地参考图"))
    options = {}
    for r in table(folder, "03"):
        if r["原表ID"] in ids and r["渠道选项ID"]:
            options[(r["原表ID"], r["来源ID"], r["渠道选项ID"])] = r["versionId"]
    for number, kind in [("05","photos"), ("04","params")]:
        for r in table(folder, number):
            pid = r["原表ID"]
            if pid not in ids:
                continue
            if kind == "photos":
                url = urlsplit(r["媒体链接"])
                if (r["类型"] not in {"商品图","商品页图","选项图","首图","详情插图","渲染图"}
                        or url.scheme not in {"http","https"} or not url.hostname
                        or re.search(r"\.(mp3|wav|mp4|webm|m4a|ogg)$", url.path, re.I)):
                    continue
            r["versionId"] = options.get((pid,r["来源ID"],r["渠道选项ID"]), "")
            records[pid][kind].append(r)
    return records


def assess(refs, records, rule, conflicts):
    reasons = []
    evidence = []
    for ref in refs:
        pid = ref.get("原表ID")
        item = records.get(pid, {})
        vid = ref.get("versionId")
        def applicable(kind):
            return [r for r in item.get(kind, []) if not r.get("versionId") or not vid or r["versionId"] == vid]
        photos = applicable("photos")
        params = applicable("params")
        verified = rule.get("verifiedPhotos", {}).get(vid) if vid else None
        confirmed = bool(verified and any(p.get("file") == verified for p in photos))
        evidence.append(dict(原表ID=pid, versionId=vid, photos=photos, params=params,
                             照片状态="人工核对同版实拍" if confirmed else "静态线索待核同版实拍" if photos else "未匹配",
                             同版实拍=verified if confirmed else None,
                             参数状态="明细待核" if params else "未匹配"))
    if len(rule.get("segments",[]))>1 and (rule.get("frameHint") or conflicts or rule.get("frameReason")):
        reasons.append("合集字幕或参数卡需核对")
    return evidence,reasons


def summary(records,segments):
    groups,_=assess(segments,records,{},False)
    result=[]
    for ref,group in zip(segments,groups):
        # 无视频帧兜底。完整原文由商品表、来源ID、渠道选项和时间轴回查。
        result.append(dict(原表ID=ref["原表ID"],versionId=ref.get("versionId",""),
            静态图=group["照片状态"],本地照片=[p["file"] for p in group["photos"] if p.get("file")],
            图源=sorted({p.get("来源ID","") for p in group["photos"]}),
            参数来源=sorted({p.get("来源ID","") for p in group["params"]})))
    return result
