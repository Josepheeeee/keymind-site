"""仅排队，检索入口不作为视频，覆盖缺口按原表 ID 计算。"""
from collections import defaultdict
import json
import re

from .catalog import table, links
from .core import queue, save
from .rules import load


def make(base):
    folder = base/"商品采集"
    needs = list(table(folder, "23"))
    targets = {r["细分品类"] for r in needs}
    absent = set(re.findall(r"KM\d+", " ".join(r["无来源原表ID"] for r in needs)))
    missing = defaultdict(list)
    for r in table(folder,"15"):
        if r["取证状态"] != "已采待核":
            missing[r["原表ID"]].append(r["核心维度"])
    products = {}
    search = []
    for r in table(folder,"14"):
        pid = r["原表ID"]
        score = (1000*(pid in absent) + 100*(r["大类"]+" · "+r["细分"] in targets)
                 + min(len(missing[pid]), 30))
        products[pid] = dict(原表ID=pid, 品类=r["大类"], 品牌=r["品牌"], 型号=r["型号"],
                             细分=r["细分"], priority=score)
        search.append(dict(products[pid], 缺项=missing[pid], 待查B站检索=r["待查B站检索"]))
    jobs, invalid = {}, []
    aliases = base/"aliases.json"
    aliases = json.loads(aliases.read_text("utf-8-sig")) if aliases.exists() else {}
    for n, field in [("09","目标链接"),("14","首条线索"),("25","录音或视频链接"),("05","媒体链接")]:
        for r in table(folder,n):
            url = r[field].strip()
            if not re.search(r"bilibili\.com/video/|youtu(?:be\.com|\.be)/", url):
                continue
            row = dict(products[r["原表ID"]], url=url, 表=n, 标题=r.get("标题",""),
                       核验状态=r.get("核验状态") or "待核视频相关性及版本", 来源ID=r.get("来源ID",""),
                       类型=r.get("类型","视频线索"))
            try:
                key, refs = next(iter(queue([row],aliases).items()))
            except ValueError:
                invalid.append(row)
                continue
            for ref in refs:
                if ref not in jobs.setdefault(key,[]):
                    jobs[key].append(ref)
    out = base/"平台"
    out.mkdir(exist_ok=True)
    save(out/"检索入口.json", sorted(search,key=lambda r:-r["priority"]))
    save(out/"待核链接.json", invalid)
    save(out/"细类缺口.json", needs)
    direct = links(folder, load(base/"rules.json")["hosts"])
    unified = {k:v["refs"] for k,v in direct.items()}
    for refs in unified.values():
        for ref in refs:
            ref["priority"] = products[ref["原表ID"]]["priority"]
    unified.update(jobs)
    ordered = sorted(unified, key=lambda k:-max(r["priority"] for r in unified[k]))
    save(out/"统一队列.json", {k:dict(refs=unified[k], url=direct[k]["url"] if k in direct else url_for(k))
                         for k in ordered})
    ranked = {k:jobs[k] for k in ordered if k in jobs}
    first = list(pilot(ranked,5))
    rest = [k for k in ranked if k not in first]
    save(out/"优先批次.json", [first]+[rest[i:i+10] for i in range(0,len(rest),10)])
    return ranked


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
