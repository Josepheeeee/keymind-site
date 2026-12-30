"""python -B -X utf8 -m pipelines.video_intake --ids KM0507 KM0508"""
import argparse
import csv
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
import subprocess
from pathlib import Path
from .source import (ROOT, Bili, SOUND, Pause, Skipped, choose, local_cc, keywords,
                     public_search, missing_pages, BV_LIMIT)
from .extract import Index, evidence, classify, MULTI, handling, continuous

sys.path.insert(0, str(ROOT / "runtime/deps"))
from . import audio


def catalog(root=ROOT, include_images=True):
    with (root / "商品采集/01_全量目录.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if Counter(r["所属大类"] for r in rows) != {"键盘": 819, "轴体": 157, "键帽": 112}:
        raise ValueError("原表数量变化")
    products = {r["原表ID"]: (r["品牌/工作室"], r["产品名称"], r["所属大类"])
                for r in rows if r["所属大类"] != "键帽"}
    if len(products) != 976:
        raise ValueError("重复编号")
    if not include_images:
        return products, {}
    images = {p.name.split("_")[0]: p.relative_to(root).as_posix()
              for p in (root / "视频补采/商品参考图").rglob("*") if p.is_file()}
    return products, images


def dump(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    temp.replace(path)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def voice(path, sha, samples, allow_asr):
    """耗时解码特征只与原音轨绑定，重新判定归属时不得复用历史产品标签。"""
    dest = path.with_name("voice.json")
    data = json.loads(dest.read_text("utf8")) if dest.exists() else {}
    changed = False
    if (data.get("sha256") != sha or data.get("rate") != audio.RATE
            or data.get("version") != 1 or data.get("duration") != len(samples)/audio.RATE):
        data = dict(sha256=sha, rate=audio.RATE, version=1, duration=len(samples)/audio.RATE,
                    spans=audio.speech(samples))
        changed = True
    if allow_asr and "aux" not in data:
        data["aux"] = audio.transcribe(samples, data["spans"])
        changed = True
    if changed:
        dump(dest, data)
    return data["spans"], data.get("aux", []) if allow_asr else []


def inspect_media(index, page, path, native, sha, intent=None):
    samples = audio.decode(path)
    length = len(samples)/audio.RATE
    if not length or any(not 0 <= a < b <= length+1 or not s.strip() for a,b,s in native):
        raise Skipped("字幕与媒体不匹配")
    spans, aux = voice(path, sha, samples, not native and intent != "typing")
    rows = native or aux
    mode = "native_cc" if native else ("asr_aux" if spans and intent != "typing" else "typing")
    return samples, spans, rows, mode


def proof_cards(index, page, rows, mode, path, samples, spans, ids):
    if not rows or not ids:
        return []
    roles = {classify(index, pid, page, rows, mode)[0] for pid in ids}
    intervals = []
    if "group" in roles or MULTI.search(page["title"]):
        # 先做声学粗选，只有连续画面确认的部分才能进入最终选窗。
        blocked = list(spans) + [(a,b) for a,b,_ in rows]
        duration = len(samples)/audio.RATE
        for a,b in audio.select(samples, [(0, duration)], blocked):
            intervals.append((a-3, b+3))
        for a,b,s in rows:
            if SOUND.search(s):
                following = next((x for x,_,_ in rows if x >= b), duration)
                if following-b >= 3:
                    intervals.append((b-1, min(following, b+26)))
    elif None in roles and sum(len(s) for _,_,s in rows) >= 20:
        intervals.append((0, 9))
    if not intervals:
        return []
    cache = path.with_name("cards.json")
    # OCR 原始文字只关联媒体、采样区间与识别版本。调整音质阈值不应重跑相同画面。
    signature = [digest(path), 1, [list(x) for x in intervals]]
    data = json.loads(cache.read_text("utf8")) if cache.exists() else {}
    previous = data.get("signature", [])
    if len(previous)==3 and isinstance(previous[1], str):
        previous[1] = 1  # 首版按整个 audio.py 记摘要，OCR 与抽帧配置相同。
    if data.get("signature") != signature:
        data = dict(signature=signature, cards=list(audio.cards(path,index,rows,intervals)))
        dump(cache,data)
    return data["cards"]


def process(pid, index, page, rows, mode, samples, spans, cards=(), occupied=()):
    """只产生带证据的候选；单段可暂存供同款互补，不能单独出成品。"""
    role, proof = classify(index, pid, page, rows, mode, cards)
    if not role or (mode == "typing" and spans):
        return None
    windows, tags = evidence(index, pid, page, rows, mode, cards, len(samples)/audio.RATE, spans)
    if role == "single" and proof == "标题与片头连续画面型号一致":
        start, stop = next((a,b) for a,b in continuous(index,pid,cards) if a < 30)
        proof = [[t,s] for t,s in cards if start <= t <= min(stop,start+1)]
    for tag in tags:
        tag.update(标题=page["title"], 归属=role, 依据=proof)
    blocked = [*spans, *((a,b) for a,b,_ in rows), *occupied]
    clips = []
    for a,b in audio.select(samples, windows, blocked):
        if rows and handling(rows,a,b):
            continue
        quality = audio.metrics(samples[round(a*audio.RATE):round(b*audio.RATE)])
        if not quality["accepted"]:
            continue
        cue = next((s for _,stop,s in reversed(rows) if 0 <= a-stop <= 25 and SOUND.search(s)), "")
        clip = dict(原表ID=pid, 视频=page["key"], 来源=mode, 起秒=a, 止秒=b, 声学=quality, 试听提示=cue,
                    归属=role, 标题=page["title"], 依据=proof)
        if role == "group":
            labels = [[t, text] for t,text in cards if a-1 <= t <= b+1 and
                      index.ids(text, index.kind[pid]) == {pid}]
            if labels and labels[0][0] <= a and labels[-1][0] >= b:
                clip["依据"] = labels
            else:
                clip["依据"] = next((s for _, stop, s in reversed(rows) if stop <= a and
                                    index.ids(s, index.kind[pid]) == {pid}), "")
        if clip["依据"]:
            clips.append(clip)
    return dict(原表ID=pid, 来源=mode, 视频=page["key"], WAV=clips, 参数=tags,
                归属=role, 标题=page["title"], 依据=proof)


def cached(key, index, client, page=None, path=None, rows=None, intent=None):
    """在线与离线共用同一个全片判定入口。不依据目录名、旧映射或片头单独认领。"""
    if not re.fullmatch(r"BV[A-Za-z0-9]{10}_p[1-9]\d*", key):
        raise Skipped("缓存键格式错误")
    bv = key.split("_")[0]
    if page is None:
        page = next((p for p in client.views.get(bv, []) if p["key"] == key), None)
    if not page or not page.get("title") or page["key"] != key or page["bvid"] != bv:
        raise Skipped("无对应分 P 标题")
    path = path or client.root/"cache"/key/"source.mp4"
    if rows is None:
        rows = local_cc(client.root, key)
    if not rows and client.tracks.get(key, {}).get("native_cc"):
        raise Skipped("原生字幕缺失，不能当作无字幕降级")
    if not rows and intent is None:
        intent = client.replayed.get(key, {}).get("intent")
    sha = digest(path)
    signature = [index.rules, sha, page["title"], page.get("cid"), intent,
                 hashlib.sha256(str(rows).encode()).hexdigest()]
    old = client.replayed.get(key, {})
    if old.get("signature") == signature:
        return old["results"], True
    samples, spans, transcript, mode = inspect_media(index, page, path, rows, sha, intent)
    ids = index.ids(page["title"])
    if MULTI.search(page["title"]) and transcript:
        ids.update(i for _,_,s in transcript for i in index.ids(s))
    cards = proof_cards(index, page, transcript, mode, path, samples, spans, ids)
    if MULTI.search(page["title"]):
        ids.update(i for _,s in cards for i in index.ids(s))
    results = []
    for pid in sorted(ids):
        item = process(pid, index, page, transcript, mode, samples, spans, cards)
        if item:
            results.append(item)
    client.replayed[key] = dict(signature=signature, results=results, mode=mode, intent=intent,
                                status="有归属证据" if results else "归属证据不足")
    client.save()
    return results, False


# 长任务按进程启动时加载的规则标记断点。运行中编辑文件不能改变后续分批的版本号。
RULES = "".join(digest(Path(__file__).with_name(f))
                for f in ("__main__.py","extract.py","audio.py","source.py"))


def build_index(products):
    index = Index(products)
    index.rules = hashlib.sha256((str(products) + RULES).encode()).hexdigest()
    return index


def merge(pid, parts, occupied):
    """参数和音频独立选源；保留各自 BV、分 P 和来源类型，禁止跨 ID 复用。"""
    parts = [p for p in parts if p["原表ID"] == pid]
    tags = []
    sources = set()
    seen = set()
    for p in sorted(parts, key=lambda p: (p["来源"] != "native_cc", -len(p["参数"]))):
        for tag in p["参数"]:
            field = tag["参数"]
            if tag["原表ID"] != pid or not tag["原句"] or tag["BV"] != p["视频"].split("_")[0]:
                continue
            if field in seen and (field, p["视频"]) not in sources:
                continue
            if tag not in tags:
                tags.append(tag)
                seen.add(field)
                sources.add((field, p["视频"]))
    clips = []
    # 先选能同时证明敲击和参数的同片版本，避免把同型号其他轴体配置当成录音配置。
    same_video = {p["视频"] for p in parts if p["参数"] and len(p["WAV"]) >= 2}
    options = sorted((c for p in parts for c in p["WAV"]), key=lambda c: (
        c["视频"] in same_video,
        (c["来源"] == "typing" or bool(c.get("试听提示")) or c["归属"] == "group"),
        c["声学"]["broadband_hits"], c["声学"]["hits"]), reverse=True)
    if options and options[0]["视频"] in same_video:
        preferred = options[0]["视频"]
        options.sort(key=lambda c: c["视频"] != preferred)
    for c in options:
        if c["原表ID"] != pid or not c["声学"]["accepted"] or not c["依据"]:
            continue
        other = [(a,b) for a,b in occupied.get(c["视频"], [])]
        other.extend((x["起秒"], x["止秒"]) for x in clips if x["视频"] == c["视频"])
        if all(c["止秒"] <= a or c["起秒"] >= b for a,b in other):
            clips.append(c.copy())
        if len(clips) == 3:
            break
    return clips, tags


def assemble(records, grouped, images):
    occupied = defaultdict(list)
    out = {}
    # 优先处理有完整证据的来源。无参数或不足两段均不发布 WAV。
    for pid in sorted(set(records) | set(grouped)):
        old = records.get(pid, {})
        parts = grouped.get(pid, [])
        clips, tags = merge(pid, parts, occupied)
        paired = bool(tags and len(clips) >= 2)
        state = "双齐" if paired else ("缺合格音频" if tags else ("缺字幕参数" if len(clips) >= 2 else "证据不足"))
        if not paired:
            clips = []
        for tag in tags:
            tag["录音同源"] = any(c["视频"] == f"{tag['BV']}_p{tag['分P']}" for c in clips)
        for clip in clips:
            occupied[clip["视频"]].append((clip["起秒"],clip["止秒"]))
        videos = list(dict.fromkeys([c["视频"] for c in clips] + [f"{t['BV']}_p{t['分P']}" for t in tags]))
        sources = {x["来源"] for x in clips+tags}
        out[pid] = dict(原表ID=pid, 静态图=images.get(pid), 状态=state, 搜源=old.get("搜源",False),
                        原生CC=old.get("原生CC",False) or any(p["来源"]=="native_cc" for p in parts),
                        来源=next(iter(sources)) if len(sources)==1 else ("mixed" if sources else None),
                        视频=videos[0] if len(videos)==1 else None, 来源列表=videos, WAV=clips, 参数=tags)
    return out


def report(records, pilot=()):
    result = {"范围":976,"已处理":len(records)}
    for name in ("搜源","原生CC","已切片打标","音频及参数"):
        count = sum(bool(r.get(name)) if name in ("搜源","原生CC") else
                    (r.get("状态") == "双齐" and 2 <= len(r["WAV"]) <= 3 and bool(r["参数"]))
                    for r in records.values())
        result[name] = {"款":count,"占比":f"{count/976:.2%}"}
    result["距90%还差"] = max(0,879-result["音频及参数"]["款"])
    if pilot:
        passed = [pid for pid in pilot if records.get(pid,{}).get("状态") == "双齐"]
        result["固定试点"] = dict(总数=len(pilot), 双齐=len(passed), 占比=f"{len(passed)/len(pilot):.2%}", 编号=passed)
    return result


def publish(records, output, client, paths):
    """从核验过的原媒体取样，先写成品，再清理上一版本明确引用的旧片。"""
    file = output/"products.json"
    previous = json.loads(file.read_text("utf8")) if file.exists() else {}
    needed = defaultdict(list)
    for pid,r in records.items():
        for clip in r["WAV"]:
            key = clip["视频"]
            clip["文件"] = f"wav/{pid}/{key}_{round(clip['起秒']*audio.RATE)}.wav"
            needed[key].append(clip)
    for key, clips in needed.items():
        src = paths.get(key,client.root/"cache"/key/"source.mp4")
        if digest(src) != client.replayed[key]["signature"][1]:
            raise Skipped("原媒体已变化，请重跑")
        samples = audio.decode(src)
        for clip in clips:
            a,b = clip["起秒"],clip["止秒"]
            dest = output/clip["文件"]
            tmp = dest.with_suffix(".tmp")
            audio.save(tmp, samples, round(a*audio.RATE)/audio.RATE, round(b*audio.RATE)/audio.RATE)
            tmp.replace(dest)
    dump(file, records)
    dump(output/"coverage.json",report(records,client.pilot))
    keep = {c["文件"] for clips in needed.values() for c in clips}
    for pid,old in previous.items():
        for clip in old["WAV"]:
            path = clip["文件"]
            if path not in keep and re.fullmatch(r"wav/KM\d{4}/BV\w{10}_p\d+_\d+\.wav",path):
                stale = (output/path).resolve()
                if stale.is_relative_to(output.resolve()):
                    stale.unlink(missing_ok=True)

LOCAL_ERRORS = (Skipped, OSError, ValueError, IndexError, subprocess.CalledProcessError)


def run(ids, products, images, client, output, cache_key=None, full=False):
    output.mkdir(parents=True, exist_ok=True)
    file = output/"products.json"
    records = json.loads(file.read_text("utf8")) if file.exists() else {}
    index = build_index(products)
    counts = Counter()
    paths = {}
    results = {}
    if not client.pilot and records:
        client.pilot = sorted(records)
        client.save()
    if cache_key:
        client.replayed.pop(cache_key,None)
    for path in sorted((client.root/"cache").glob("BV*_p*/source.mp4")):
        key = path.parent.name
        prior = client.replayed.get(key, {})
        if (not full and key != cache_key and not prior.get("results")
                and prior.get("signature", [None])[0] == index.rules):
            continue
        try:
            parts,reused = cached(key,index,client)
        except LOCAL_ERRORS as exc:
            counts["异常"] += 1
            print(key,type(exc).__name__,"已隔离",flush=True)
            continue
        results[key] = parts
        counts["扫描"] += 1
        counts["复用"] += int(reused)
        counts["归属"] += bool(parts)
        if not reused:
            print(key,[(p["原表ID"],len(p["WAV"]),len(p["参数"])) for p in parts],flush=True)

    def current_records():
        grouped = defaultdict(list)
        # 主库只保留已开始的记录，停批时不能把排队中的 ID 记成已处理。
        selected = set(client.pilot) | set(records)
        for parts in results.values():
            for part in parts:
                pid = part["原表ID"]
                if client.root.parent.name == "fresh" and pid not in selected:
                    continue
                if pid in selected or part["WAV"] or part["参数"]:
                    grouped[pid].append(part)
        base = {pid: records.get(pid, {}) for pid in selected | {
            k for k,r in records.items() if r.get("搜源")}} if selected else records
        return assemble(base, grouped, images)

    def finish():
        current = current_records()
        publish(current,output,client,paths)
        print(dict(counts),report(current,client.pilot),flush=True)

    try:
        for pos,pid in enumerate(ids):
            print(pid, *products[pid],flush=True)
            stats = records.setdefault(pid,dict(搜源=False,原生CC=False))
            def gap():
                # 和发布共用时段互斥及证据检查。未发布的片段也能定向触发补参数。
                return current_records()[pid]["状态"]
            if gap() == "双齐":
                continue
            if client.pending:
                raise Pause(client.pending["reason"])
            def exact(label):
                return pid in index.ids(label)
            def relevant(label):
                return exact(label) or (MULTI.search(label) and
                        any(b in label.casefold() for b in index.brands[pid]))
            flags = dict(搜源=False,原生CC=False)
            try:
                for page, rows, mode in choose(client,products[pid],relevant,flags,exact,pid=pid,gap=gap):
                    key = page["key"]
                    if key in results or key+"/video" in client.skipped:
                        continue
                    try:
                        path = client.download(page,rows)
                        parts,_ = cached(key,index,client,page,path,rows,mode if not rows else None)
                        results[key] = parts
                        paths[key] = path
                    except LOCAL_ERRORS as exc:
                        print(page["key"],type(exc).__name__,"单条跳过",flush=True)
                        continue
                    if gap() == "双齐":
                        break
            finally:
                for flag,value in flags.items():
                    stats[flag] |= value
            if pos+1 < len(ids) and gap() == "双齐":
                finish()
    finally:
        finish()


def replay(products, images, root=ROOT):
    run([],products,images,Bili(root),root/"v2",full=True)


def fresh_run(name, searches, products, searcher=None):
    """来自本次检索的公开 BV。每个试验只允许创建一次，绝不回填旧数据。"""
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", name):
        raise Pause("试验名称无效")
    if not isinstance(searches,dict) or not searches or not set(searches)<=products.keys():
        raise Pause("试点需要有效原表 ID 及其本次搜索结果")
    root = ROOT/"fresh"/name
    if root.exists():
        raise Pause("试验目录已存在，拒绝混用")
    root.mkdir(parents=True)
    client = Bili(root,searcher=searcher)
    client.pilot = list(searches)
    for pid,terms in searches.items():
        if not isinstance(terms,dict) or not set(terms)<=set(keywords(products[pid])):
            raise Pause(f"{pid} 未知检索词")
        client.ingest(terms)
    client.save()
    try:
        for start in range(0,len(searches),10):
            run(client.pilot[start:start+10],products,{},client,root/"v2")
    except Pause:
        show_queries(client,client.pilot,products)
        raise


def show_queries(client,ids,products):
    """输出缺口页模板。缺页用 null，只有核实没有结果才可传 []。"""
    path = client.root/"v2/products.json"
    records = json.loads(path.read_text("utf8")) if path.exists() else {}
    todo = {}
    if client.pending:
        entry = client.pending
        todo[entry["term"]] = {str(entry["page"]):None}
    for pid in ids:
        gap = records.get(pid,{}).get("状态","证据不足")
        if gap == "双齐" or len(client.progress.get(pid,[]))>=BV_LIMIT:
            continue
        for term,page in missing_pages(client,products[pid],gap,set(client.progress.get(pid,[]))):
            todo[term] = {str(page):None}
    print(json.dumps(todo,ensure_ascii=False,indent=2))


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--ids",nargs="+")
    group.add_argument("--cached",metavar="BV…_p1")
    group.add_argument("--replay",action="store_true")
    group.add_argument("--retry-videos", action="store_true",
                       help="仅补下已核实分 P 的旧版单次失败视频，不重新搜源或查 CC")
    group.add_argument("--fresh", metavar="NAME")
    group.add_argument("--query-template", nargs="+", metavar="ID",
                       help="从原表生成全新试点的分组检索词，忽略全部已有结果")
    parser.add_argument("--session", metavar="NAME", help="仅用于独立试点回放或续跑")
    parser.add_argument("--queries",action="store_true")
    parser.add_argument("--external",action="store_true",help="只用已缓存或标准输入的公开候选，不自动搜新页")
    parser.add_argument("--retry-search",action="store_true",help="仅对相同搜索页的网络连接故障重试一次")
    group.add_argument("--batch",type=int,choices=range(1,99),metavar="1..98")
    args = parser.parse_args()
    if args.queries and not (args.ids or args.batch):
        parser.error("--queries 仅供 --ids 或 --batch 离线列出缺口")
    if args.retry_search and (not args.ids or args.queries or args.external):
        parser.error("--retry-search 仅用于 --ids 在线续跑")
    products,images = catalog(include_images=not (args.fresh or args.session or args.query_template))
    if args.query_template:
        if args.session or args.queries or not set(args.query_template) <= products.keys():
            parser.error("全新检索模板只接收原表键盘和轴体 ID")
        seen = set()
        template = {}
        for pid in dict.fromkeys(args.query_template):
            terms = [term for term in keywords(products[pid]) if term not in seen]
            template[pid] = dict.fromkeys(terms, None)
            seen.update(terms)
        print(json.dumps(template, ensure_ascii=False, indent=2))
        return
    root = ROOT
    if args.session:
        if args.fresh or not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", args.session):
            parser.error("试验名称无效")
        root = ROOT/"fresh"/args.session
        if not (root/"v2/source_cache.json").is_file():
            parser.error("试验不存在")
    if args.fresh:
        try:
            return fresh_run(args.fresh, json.load(sys.stdin), products,None if args.external else public_search)
        except (Pause, json.JSONDecodeError) as exc:
            raise SystemExit(f"停批：{exc}") from None
    if args.replay:
        return replay(products,images,root)
    if args.retry_videos:
        try:
            return Bili(root).retry_videos()
        except Pause as exc:
            raise SystemExit(f"停批：{exc}") from None
    ids = list(products)[(args.batch-1)*10:args.batch*10] if args.batch else args.ids or []
    if not set(ids) <= products.keys() or len(ids)>10:
        parser.error("每批最多十款，仅限原表键盘或轴体")
    if args.cached and not re.fullmatch(r"BV[A-Za-z0-9]{10}_p[1-9]\d*",args.cached):
        parser.error("缓存键格式错误")
    client = Bili(root,searcher=public_search if ids and not args.external and not args.queries else None)
    if args.session:
        if not set(ids).issubset(client.pilot):
            parser.error("独立试点只允许续跑本批原表 ID")
    if args.queries:
        return show_queries(client,ids,products)
    try:
        raw = "" if args.cached or sys.stdin.isatty() else sys.stdin.read().strip()
        if raw:
            candidates = json.loads(raw)
            allowed = {term for pid in ids for term in keywords(products[pid])}
            if not isinstance(candidates,dict) or not set(candidates)<=allowed:
                raise Pause("只接收原表键盘、轴体生成的检索词")
            client.ingest(candidates)
        if args.retry_search:
            task = client.pending
            if not task or not any(task["term"] in keywords(products[pid]) for pid in ids):
                raise Pause("所选型号没有待恢复的搜索页")
            client.search_page(task["term"],task["page"],retry_network=True)
        run(list(dict.fromkeys(ids)),products,images,client,root/"v2",args.cached)
    except json.JSONDecodeError:
        raise SystemExit("请通过标准输入提供浏览器候选 JSON") from None
    except Pause as exc:
        show_queries(client,ids,products)
        raise SystemExit(f"停批：{exc}") from None


if __name__ == "__main__":
    main()
