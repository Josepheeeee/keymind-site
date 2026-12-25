"""仅排队，检索入口不作为视频，覆盖缺口按原表 ID 计算。"""
from collections import defaultdict
import json
import re

from pathlib import Path
from . import rules, catalog, core
from .core import BV
from .catalog import table
from .core import queue, save
ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / ".local/intake"
KEY = BV+r"_p[1-9]\d*"


def read(path, default):
    return json.loads(path.read_text("utf-8-sig")) if path.exists() else default


def samples():
    doc = (ROOT/"docs/technical/11-商品视频批量采集方案.md").read_text("utf8")
    return [{"id": code, "型号": name} for name, code in
            re.findall(r"\[([^\]]+)\]\(https://www.bilibili.com/video/("+BV+r")/\)", doc)]


def mapped_samples(base):
    settings = rules.load(base/"rules.json")["videos"]
    folder = base/"商品采集"
    products = {r["原表ID"]:r for r in catalog.table(folder,"01")} if folder.exists() else {}
    rows = []
    for sample in samples():
        rule = settings.get(sample["id"]+"_p1",{})
        for pid in rule.get("原表ID") or [""]:
            p = products.get(pid,{})
            rows.append(dict(sample, 原表ID=pid, 品类=rule.get("category",""),
                             品牌=p.get("品牌/工作室",""), 型号=p.get("产品名称",sample["型号"]),
                             标题=sample["型号"], 核验状态="型号线索，区间与同版待核"))
    return rows


def video_key(value):
    """只接受完整的公开视频页。时间锚点不参与去重。"""
    from urllib.parse import urlsplit,parse_qs
    value=value.strip()
    if re.fullmatch(KEY,value):
        return value
    if re.fullmatch(core.BV,value):
        return value+"_p1"
    u=urlsplit(value)
    m=re.fullmatch(r"/video/("+core.BV+r")/?",u.path)
    parts=parse_qs(u.query,keep_blank_values=True).get("p",["1"])
    if (u.scheme!="https" or u.netloc.lower() not in {"www.bilibili.com","m.bilibili.com","bilibili.com"}
            or not m or len(parts)!=1 or not re.fullmatch("[1-9][0-9]*",parts[0])):
        raise ValueError("需要唯一 BV 和合法分 P 的 B 站视频页")
    return m[1]+"_p"+parts[0]

def url_for(key):
    if key.startswith("yt_"):
        return "https://www.youtube.com/watch?v="+key[3:]
    vid, part = key.removeprefix("bili_").split("_p")
    return f"https://www.bilibili.com/video/{vid}/?p={part}"


def pilot(jobs, count):
    picked = {}
    for prefix in ("bili_", "yt_"):
        options = [k for k,refs in jobs.items() if k.startswith(prefix) and
                   (prefix != "yt_" or any(r["类型"]=="试听视频入口" for r in refs))]
        seen = set()
        for k in options:
            pid = jobs[k][0]["原表ID"]
            if pid in seen:
                continue
            picked[k] = jobs[k]
            seen.add(pid)
            if len(seen) == count:
                break
    return picked


def products(base):
    needs = list(table(base/"商品采集","23"))
    missing = set(re.findall(r"KM\d+", " ".join(r["无来源原表ID"] for r in needs)))
    types = {r["细分品类"] for r in needs}
    gaps = defaultdict(int)
    for row in table(base/"商品采集","15"):
        if row["取证状态"] != "已采待核":
            gaps[row["原表ID"]] += 1
    result = {}
    for row in table(base/"商品采集","14"):
        pid = row["原表ID"]
        score = 1000*(pid in missing)+100*(row["大类"]+" · "+row["细分"] in types)
        result[pid] = dict(原表ID=pid, 品类=row["大类"], 型号=row["型号"], 品牌=row["品牌"],
                           细分=row["细分"], priority=score+min(gaps[pid],30))
    if set(result) != {r["原表ID"] for r in table(base/"商品采集","01")}:
        raise ValueError("检索表与目录原表ID不一致")
    return result


def plan(base):
    from . import bili_search as search
    products_by_id = products(base)
    root = base/"采音/网址发现"
    root.mkdir(parents=True,exist_ok=True)
    jobs = search.discover(base,products_by_id)
    held = read(base/"restricted.json",{})
    previews = read(base/"采音/bdown/字幕预查.json",{})
    rows, queue = [], []
    for pid, product in sorted(products_by_id.items(),key=lambda x:-x[1]["priority"]):
        candidates = jobs.get(pid,{})
        term, alt = search.keywords(product)
        for role,words in [("讲解",("评测","开箱","横评","对比")),("试音",("打字音","试听"))]:
            options = []
            for key,title in candidates.items():
                cached = (base/"cache"/key/"source.mp4").exists()
                preview = previews.get(key,{})
                if not cached and (key in held or "bili_"+key in held or "暂停" in preview
                                   or preview.get("状态") in {"预查不合格","字幕异常待核"}):
                    continue
                signal = search.TALK if role=="讲解" else search.SOUND_ONLY
                if not signal.search(title):
                    continue
                options.append((not cached,not preview.get("句数"),not search.DENSE.search(title),key))
            key = min(options)[-1] if options else ""
            state = "待搜索" if not key else "待预查" if min(options)[0] else "已缓存待核"
            if state=="待预查":
                queue.append(key)
            queries = [search.search_url(name+" "+word) for name in dict.fromkeys((term,alt))
                       if name for word in words]
            rows.append([pid,product["品类"],product["品牌"],product["型号"],role,state,
                         url_for(key) if key else "",term," ".join(queries)])
    search.write_plan(root/"分款双来源.csv",rows)
    batch = list(dict.fromkeys(queue))[:30]
    (root/"分款首选.txt").write_text("".join(url_for(k)+"\n" for k in batch),encoding="utf8")
    print("目录",len(products_by_id),"用途行",len(rows),"待预查",len(batch))
