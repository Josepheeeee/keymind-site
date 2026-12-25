"""按原表生成桌面检索包，离线筛选人工收集的 BV，绝不发起网络请求。"""
import argparse
import csv
from collections import Counter
import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import quote, parse_qs, urlsplit

from .catalog import table
from .core import BV, save
from .planning import url_for
from .rules import load

BASE = Path(__file__).resolve().parents[2]/".local/intake"
AUDIO = "纯音频（无音频选项时最低画质解复用）"
VIDEO = "360p MP4（无此档取最低可用画质）"
MULTI = re.compile(r"合集|横评|对比|多款|多轴|[两二三四五六七八九十\d]+(?:款|把|种轴)|改装前后|\bvs\.?\b",re.I)
SOUND = re.compile(r"打字[声音]|键声|试音|试听|测评|评测|试打|音测|打字测试|敲击|sound test|typing",re.I)
JUNK = re.compile(r"抽奖|直播回放|带货|秒杀|优惠券|切片搬运|纯水视频|求助|无声版|无声音")
COLUMNS = ["原表ID","BV","标题","时长","UP主","分P"]
FIELDS = ["状态","原表ID","品类","品牌","型号","BV","分P","标题","时长秒","UP主","建议形式",
          "主词","备选词","关键词","链接","别名关键词","别名链接","来源","核验状态"]


def read(path, default):
    return json.loads(path.read_text("utf-8-sig")) if path.exists() else default


def write_csv(path, rows, fields=FIELDS):
    with path.open("w",encoding="utf-8-sig",newline="") as f:
        writer = csv.DictWriter(f,fieldnames=fields,extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k:("'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@"))
                                 else v) for k,v in row.items()})


def seconds(value):
    value = str(value).strip().replace("：",":")
    if re.fullmatch(r"\d+",value):
        return int(value)
    if not re.fullmatch(r"(?:\d+:)?\d+:[0-5]\d",value):
        return None
    pieces = list(map(int,value.split(":")))
    if len(pieces)==3 and pieces[1]>=60:
        return None
    return sum(n*60**i for i,n in enumerate(reversed(pieces)))


def names(value):
    text = unicodedata.normalize("NFKC",value)
    aliases = re.findall(r"\(([^()]*)\)",text)
    raw = re.sub(r"[()]", "", re.sub(r"\([^()]*\)", " ", text))
    parts = [" ".join(v.split()) for v in re.split(r"[/、|]",raw) if v.strip()]
    for v in aliases:
        v = v.strip()
        # 括号里也可能是配列、压力、版本或功能说明，不能当成独立型号。
        if not v or "/" in v or re.search(r"配列|带触|指纹版|套件键盘|经典|光轴版|开源正交|^Gen\s*\d|^\d+g$",v,re.I):
            continue
        parts.append(v)
    return list(dict.fromkeys(parts))


def matches(model, title):
    def norm(text):
        return unicodedata.normalize("NFKC",text).lower()
    title = norm(title)
    # 允许型号内的空格和连字符，避免 AL75 命中 opal75、QK80 命中 QK80N。
    for name in names(norm(model)):
        token = re.sub(r"[\s._:-]", "", name)
        if len(token)<2 or token.isdigit():
            continue
        pattern = r"[\s._:-]*".join(map(re.escape, token))
        left = r"(?<![a-z0-9])" if token[0].isascii() else ""
        right = r"(?![a-z0-9]|\s*[-_]?\s*(?:pro|max|plus|mk\d+|v\d+)\b)" if token[-1].isascii() else ""
        if re.search(left+pattern+right, title):
            return True
    return False


def filter_rows(rows, products):
    accepted, rejected = {}, []
    short = set()
    for row in rows:
        pid, bv = row["原表ID"].strip(), row["BV"].strip()
        title = row["标题"].strip()
        part = str(row.get("分P") or "1").strip().lower().removeprefix("p")
        product = products.get(pid)
        duration = seconds(row["时长"])
        reason = None
        if not product or product["品类"] not in ("轴体","键盘"):
            reason = "非本轮原表ID"
        elif not re.fullmatch(BV,bv) or not re.fullmatch("[1-9][0-9]*",part):
            reason = "BV 或分 P 无效"
        elif JUNK.search(title):
            reason = "低相关标题"
        elif not matches(product["型号"],title):
            reason = "标题未命中具体型号"
        elif duration is None and str(row["时长"] or "").strip() not in ("","未知","待核","待核时长","-"):
            reason = "时长格式错误"
        elif duration is not None and duration < 60:
            reason = "不足60秒"
            short.add(f"{bv}_p{part}")
        elif duration is not None and duration > 3600 and re.search("直播|stream|搬运",title,re.I):
            reason = "长直播或搬运，待核目标时段"
        if reason:
            rejected.append(dict(row,原因=reason))
            continue
        key = f"{bv}_p{part}"
        score = 3*bool(MULTI.search(title))+2*bool(SOUND.search(title))
        job = accepted.setdefault(key,dict(BV=bv,分P=part,标题=title,时长秒=duration,
            UP主=row.get("UP主") or "待核",链接=url_for(key),score=score,refs=[],来源=[]))
        if job["时长秒"] is None:
            job["时长秒"] = duration
        elif duration is not None and job["时长秒"] != duration:
            job["conflict"] = True
        job["score"] = max(score,job["score"])
        if row.get("UP主"):
            job["UP主"] = row["UP主"]
        source = row.get("来源","检索结果")
        if source not in job["来源"]:
            job["来源"].append(source)
        if not any(ref["原表ID"]==pid for ref in job["refs"]):
            job["refs"].append(dict(product,versionId="",configuration="",
                核验状态=row.get("核验状态") or "标题初筛，相关性与版本待核"))
    result = {}
    for key, job in sorted(accepted.items(),key=lambda item:-item[1]["score"]):
        if key in short:
            continue
        if job.get("conflict"):
            rejected.append(dict(job,原因="同一分 P 时长冲突"))
            continue
        multi = len(job["refs"])>1 or job["score"]>=3
        job.update(建议形式=VIDEO if multi else AUDIO,通过=True,
                   状态="待核时长/可导出" if job["时长秒"] is None else "待导出")
        result[key] = job
    return result, rejected


def batches(rows):
    if not rows:
        return []
    count = (len(rows)+49)//50
    size, extra = divmod(len(rows),count)
    if size < 30:
        # 不足 30 或 51–59 时无法均分为 30–50；保留独立尾批。
        return [rows[:30],rows[30:]] if count==2 else [rows]
    groups = []
    pos = 0
    for i in range(count):
        n = size+int(i<extra)
        groups.append(rows[pos:pos+n])
        pos += n
    return groups


def keywords(product):
    def split(text, *, is_brand=False):
        parts = names(text) or [""]
        if is_brand:
            for group in re.findall(r"\(([^()]+/[^()]+)\)",unicodedata.normalize("NFKC",text)):
                parts.extend(v.strip() for v in reversed(group.split("/")) if v.strip())
        primary = next((v for v in parts if re.search("[一-龥]",v)),parts[0])
        alt = next((v for v in parts if v!=primary and re.search("[a-zA-Z]",v)), "")
        return primary,alt or next((v for v in parts if v!=primary),"")

    def make(brand, model):
        prefix, suffix = brand.split(), model.split()
        for size in range(min(len(prefix),len(suffix)),0,-1):
            if " ".join(prefix[-size:]).casefold()==" ".join(suffix[:size]).casefold():
                prefix = prefix[:-size]
                break
        return " ".join(prefix+suffix)

    brand, other_brand = split(product["品牌"],is_brand=True)
    model, other_model = split(product["型号"])
    # 并列型号不一定是同款译名，切换品牌语言时保持主型号。
    if other_brand and re.search(r"[/／、|]",product["型号"]):
        other_model = ""
    main = make(brand,model)
    alias = make(other_brand or brand,other_model or model)
    return main, alias if alias.casefold()!=main.casefold() else ""


def tasks(products, linked, shortfalls):
    targets = {r["细分品类"] for r in shortfalls}
    absent = set(re.findall(r"KM\d+", " ".join(r["无来源原表ID"] for r in shortfalls)))
    rows = []
    for pid, p in products.items():
        if p["品类"] not in ("轴体","键盘") or pid in linked:
            continue
        switch = p["品类"]=="轴体"
        core = p["细分"].startswith("机械键盘")
        priority = (1000*(switch or core)+500*(pid in absent)
                    +100*(p["品类"]+" · "+p["细分"] in targets)+min(30,len(p.get("缺项",[]))))
        main, alt = keywords(p)
        def query(term):
            if not term:
                return ""
            suffix = ("试听" if "轴" in term else "轴体 试听") if switch else "打字音"
            return term+" "+suffix
        keyword, alias = query(main), query(alt)
        search_url = "https://search.bilibili.com/all?keyword="
        rows.append(dict(p,状态="待搜索",主词=main,备选词=alt,关键词=keyword,priority=priority,
                         链接=search_url+quote(keyword),别名关键词=alias,
                         别名链接=search_url+quote(alias) if alias else "",
                         来源="无影音链接",核验状态="尚无 BV"))
    ordered = sorted(rows,key=lambda x:(-x["priority"],x["原表ID"]))
    switches = [r for r in ordered if r["品类"]=="轴体"]
    keyboards = [r for r in ordered if r["品类"]=="键盘"]
    # 前几批交替覆盖轴体和核心键盘，避免一个品类耗尽首批名额。
    return [pool[i] for i in range(max(len(switches),len(keyboards)))
            for pool in (switches,keyboards) if i<len(pool)]


def flatten(job):
    row = dict(job,来源=" / ".join(job["来源"]))
    for field in ("原表ID","品类","品牌","型号","核验状态"):
        row[field] = " / ".join(dict.fromkeys(r[field] for r in job["refs"]))
    return row


def first_list(regression, candidates, gaps):
    result, used, known = [], set(), set()
    for sample in regression:
        bv, title = sample["id"], sample["型号"]
        known.add(bv)
        used.update(sample.get("原表ID",[]))
        multi = MULTI.search(title) or sample.get("需画面")
        result.append(dict(状态="回归待导出",型号=title,品类=sample.get("品类",""),BV=bv,分P=1,来源="回归",
                           原表ID=" / ".join(sample.get("原表ID",[])),品牌=sample.get("品牌",""),
                           链接=url_for(bv+"_p1"),建议形式=VIDEO if multi else AUDIO,
                           核验状态=sample.get("核验状态","同版待核")))
    for job in candidates.values():
        ids = {r["原表ID"] for r in job["refs"]}
        if len(result)>=30 or job["BV"] in known or ids <= used:
            continue
        result.append(flatten(job))
        known.add(job["BV"])
        used.update(ids)
    result.extend(gaps[:max(0,50-len(result))])
    return result


def build(base, regression):
    folder, platform = base/"商品采集", base/"平台"
    out = platform/"B站检索"
    inbox = out/"候选输入"
    inbox.mkdir(parents=True,exist_ok=True)
    entries = {r["原表ID"]:r for r in read(platform/"检索入口.json",[])}
    products, linked, rows = {}, set(), []
    for r in table(folder,"14"):
        pid = r["原表ID"]
        products[pid] = dict(原表ID=pid, 品类=r["大类"], 品牌=r["品牌"], 型号=r["型号"],
                             细分=r["细分"], 缺项=entries.get(pid,{}).get("缺项",[]))
        if re.search(r"bilibili\.com/video/|douyin\.com/video/|youtu(?:be\.com|\.be)/",r["首条线索"]):
            linked.add(pid)
    for job in read(platform/"统一队列.json",{}).values():
        linked.update(ref["原表ID"] for ref in job["refs"])
    for n,field in [("05","媒体链接"),("25","录音或视频链接"),("09","目标链接")]:
        for r in table(folder,n):
            url = r[field].strip()
            if not url.startswith(("http://","https://")):
                continue
            if (n=="25" or r.get("来源层次")=="视频线索" or re.search("试听|影音",r.get("类型",""))
                    or re.search(r"\.(?:mp4|mp3|m4a|wav|webm|ogg)(?:[?#]|$)",url,re.I)):
                linked.add(r["原表ID"])
            if n=="09":
                match = re.search(r"/video/("+BV+r")(?:/|$)",urlsplit(url).path)
                if not match:
                    continue
                linked.add(r["原表ID"])
                stamp = re.search(r"(?:_bilibili|^)\s*((?:\d+:)?\d+:\d\d)\s",r["摘要"],re.I)
                rows.append(dict(原表ID=r["原表ID"], BV=match[1], 标题=r["标题"],
                    时长=stamp[1] if stamp else "", 分P=parse_qs(urlsplit(url).query).get("p",["1"])[0],
                    来源="09 摘要", 核验状态=r["核验状态"]))
    for path in sorted(inbox.glob("*.csv")):
        with path.open(encoding="utf-8-sig",newline="") as f:
            reader = csv.DictReader(f)
            if not set(COLUMNS[:5]) <= set(reader.fieldnames or []):
                raise ValueError(f"{path.name} 缺少必需表头 {COLUMNS[:5]}")
            for r in reader:
                if not all(r.get(k) is not None for k in COLUMNS[:5]):
                    raise ValueError(f"{path.name} 第 {reader.line_num} 行不完整")
                rows.append({**r,"来源":path.name})
    settings = load(base/"rules.json")["videos"]
    linked.update(pid for rule in settings.values() for pid in rule.get("原表ID",[]))
    accepted, rejected = filter_rows(rows,products)
    linked.update(ref["原表ID"] for job in accepted.values() for ref in job["refs"])
    gaps = tasks(products,linked,list(table(folder,"23")))
    packs = batches(gaps)
    save(out/"待导出.json",accepted)
    save(out/"待核与排除.json",rejected)
    save(out/"检索批次.json",packs)
    write_csv(out/"候选模板.csv",[],COLUMNS)
    write_csv(out/"待导出.csv",map(flatten,accepted.values()))
    for i, pack in enumerate(packs,1):
        write_csv(out/f"检索-{i:03}.csv",pack)
    annotated = []
    for sample in regression:
        rule = settings.get(sample["id"]+"_p1",{})
        ids = rule.get("原表ID",[])
        note = "同版待核"
        if rule.get("unmatched"):
            note += "，未关联："+"、".join(rule["unmatched"])
        annotated.append(dict(sample,品类=rule.get("category",""),原表ID=ids,核验状态=note,
                              品牌=" / ".join(products[pid]["品牌"] for pid in ids),
                              需画面=bool(rule.get("frameHint") or rule.get("frameReason"))))
    first = first_list(annotated,accepted,gaps)
    write_csv(base/"首批50款.csv",first)
    print(dict(缺口=len(gaps),各批=list(map(len,packs)),待导出=len(accepted),
               首批=dict(Counter(r["状态"] for r in first))))


if __name__=="__main__":
    from .__main__ import samples
    argparse.ArgumentParser(description=__doc__).parse_args()
    build(BASE,samples())
