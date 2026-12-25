import argparse
import json
import os
import re
import time
import zipfile
from urllib.error import HTTPError
from urllib.parse import urlsplit
from pathlib import Path

from . import media, catalog, rules, evidence, planning
from .core import BV, TRACKS, asr_intervals, cut, digest, extract, parse, queue, save, stage, windows

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / ".local/intake"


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


def import_srt():
    source = BASE/"视频补采.zip"
    if source.exists():
        with zipfile.ZipFile(source, metadata_encoding="utf8") as z:
            for name in z.namelist():
                if re.fullmatch("视频补采/字幕/"+BV+r"\.srt", name):
                    dest = BASE/"视频补采/字幕"/Path(name).name
                    if not dest.exists():
                        dest.write_bytes(z.read(name))


def restrict(args, key, host, reason):
    # 429 表示主机限流，其余失败仅暂停当前条目。
    args.restricted[key] = reason
    save(BASE/"restricted.json", args.restricted)
    if re.search(r"\b429\b", reason):
        args.stopped[host] = reason
        save(args.out/"paused.json", args.stopped)


def process(key, refs, args):
    direct = args.links.get(key)
    local = key.removeprefix("bili_")
    vid, part = local.split("_p") if not direct and not key.startswith("yt_") else (key, "1")
    url = direct["url"] if direct else planning.url_for(key)
    folder = BASE/"cache"/local
    folder.mkdir(parents=True, exist_ok=True)
    path = folder/"state.json"
    state = read(path, {})
    row = dict(key=key, url=url, refs=refs, gaps=[], clips=[], cues=[], hits=0)
    gaps = row["gaps"]
    host = urlsplit(url).hostname
    restriction = next((args.restricted[k] for k in (key,local,"bili_"+local)
                        if k in args.restricted), args.stopped.get(host))
    paused = restriction is not None
    if paused:
        gaps.append(restriction)
    if direct and args.limit > 0 and not paused:
        if not any((folder/n).exists() for n in ("source.mp4","audio.bin")):
            args.limit -= 1
            row["attempted"] = True
            try:
                catalog.download(direct, folder)
            except (OSError, ValueError, RuntimeError) as exc:
                reason = ("HTTP "+str(exc.code) if isinstance(exc, HTTPError)
                          else str(exc) if isinstance(exc, ValueError) else type(exc).__name__)
                restrict(args, key, host, reason)
                gaps.append(reason)
    for name in TRACKS:
        state.setdefault(name, {"status": "pending"})
    def missing(track, reason):
        state[track] = dict(status="pending", reason=reason, attempts=state[track].get("attempts", 0))
        gaps.append(reason)

    video, audio, wav = (folder/n for n in ("video.bin", "audio.bin", "decoded.wav"))
    combined = folder/"source.mp4"
    if combined.exists():
        video = combined
        if not audio.exists():
            audio = combined
    rule = args.rules["videos"].get(key, args.rules["videos"].get(local, {}))
    if rule.get("unmatched"):
        row["unmatched"] = rule["unmatched"]
        gaps.append("未关联原表："+"、".join(rule["unmatched"]))
    meta = folder/"metadata.json"
    if getattr(args, "pilot", None) and args.fetch == "audio" and not paused and not meta.exists():
        row["probeAttempted"] = True
        try:
            save(meta, media.probe(url))
        except (RuntimeError, ValueError) as exc:
            restrict(args,key,host,str(exc))
            gaps.append(str(exc))
            paused = True
    if meta.exists():
        row["metadata"] = read(meta,{})
    if args.fetch == "audio" and not paused and not direct and not audio.exists():
        row["attempted"] = True
        try:
            media.fetch(url, audio, False)
        except (OSError, ValueError, RuntimeError) as exc:
            gaps.append(str(exc))
            restrict(args, key, host, str(exc))

    durations = {}
    for track, src in (("video", video), ("audio", audio)):
        if track == "video" and not src.exists():
            state[track] = {"status": "optional"}
            continue
        if not src.exists():
            missing(track, "缺"+track)
            continue
        prev = state[track].get("attempts", 0)
        try:
            durations[track] = stage(state, path, track, [digest(src), 1],
                                     lambda: media.decode(src, wav) if track == "audio"
                                     else media.video_duration(src), [wav] if track == "audio" else [])
            if track == "audio" and state[track]["attempts"] == prev:
                row["hits"] = 1
        except (ValueError, RuntimeError, OSError) as e:
            gaps.append(track+str(e))
    duration = durations.get("audio")
    if len(durations) == 2 and abs(duration-durations["video"]) > 1500:
        gaps.append("音画时长不符")
        duration = None
    row["durations"] = durations
    srt = BASE/"视频补采/字幕"/(local+".srt")
    if not srt.exists() and part == "1":
        srt = srt.with_name(vid+".srt")
    cues = []
    bad = False
    if srt.exists():
        try:
            cues = stage(state, path, "subtitle", [digest(srt), duration, 1],
                         lambda: parse(srt.read_text("utf-8-sig"), duration))
        except ValueError as exc:
            gaps.append(str(exc))
            bad = True
    else:
        missing("subtitle", "直链无外挂字幕" if direct else "待提取字幕")
    plan = args.second.get(key)
    second = plan is not None or bool(duration and not cues and not bad)
    plan = plan or {}
    rules.validate(plan)
    blocked = [tuple(pair) for pair in rule.get("blocked", []) + plan.get("blocked", [])]
    aux = BASE/"asr_aux"/(local+".json")
    if duration and aux.exists():
        try:
            intervals = asr_intervals(aux, duration)
            row["asr_aux"] = dict(source="asr_aux", intervals=intervals)
            blocked.extend(intervals)
        except ValueError as exc:
            gaps.append("辅助避让时间轴无效："+str(exc))
            bad = True
    segments = plan.get("segments", rule.get("segments", []))
    if "frameHint" in rule:
        row["frameHint"] = rule["frameHint"]
    if cues:
        row["cues"] = stage(state, path, "extraction",
                            [cues, args.rules["tags"], args.rules["suspects"], 3],
                            lambda: extract(cues, args.rules))
        if any(c["conflicts"] for c in row["cues"]):
            gaps.append("ASR 疑点待核")
        row["windows"] = list(windows(cues, duration or cues[-1]["end"], blocked, second))
        if not duration:
            gaps.append("片长和片尾待核")
    else:
        missing("extraction", "无有效字幕证据")
    row.update(blocked=blocked, segments=segments, passNumber=2 if second else 1, notes=plan.get("notes", ""))
    if duration and not bad and (cues or second):
        threshold = int(plan.get("threshold", 60 if second else 100))
        standalone = bool(direct and not direct["video"])
        def slice_audio():
            report = {}
            clips = cut(wav, cues, BASE/"试听", blocked, second, threshold, segments,
                        standalone=standalone, diagnostics=report)
            return dict(clips=clips, audioQC=report)
        row.update(stage(state, path, "slicing",
                         [state["audio"]["sig"], cues, second, blocked, threshold, segments, standalone, 4],
                         slice_audio, lambda result: [BASE/"试听"/c["file"] for c in result["clips"]]))
        if row["audioQC"].get("reason"):
            gaps.append(row["audioQC"]["reason"])
    else:
        missing("slicing", "暂不可切")
    row["evidence"], reasons = evidence.assess(segments or refs, getattr(args,"records",{}),
        {**rule, **plan}, any(c["conflicts"] for c in row["cues"]))
    row["frameReasons"] = reasons
    if any(not e["params"] for e in row["evidence"]):
        gaps.append("缺详细参数")
    if any(not e["photos"] for e in row["evidence"]):
        gaps.append("缺照片线索")
    elif any(not e["同版实拍"] for e in row["evidence"]):
        gaps.append("静态照片待核同版实拍")
    times = sorted(set(plan.get("frames", []))) if reasons else []
    if any(type(t) is not int or t < 0 for t in times):
        raise ValueError("抽帧时间必须为非负整数毫秒")
    if times and args.fetch == "video" and not paused and not video.exists():
        try:
            if direct and direct["video"]:
                catalog.download(direct, folder, video=True)
                video = combined
            elif not direct:
                media.fetch(url, video, True)
            if video.exists():
                durations["video"] = stage(state,path,"video",[digest(video),1],lambda: media.video_duration(video))
        except (OSError, ValueError, RuntimeError) as exc:
            reason = "HTTP "+str(exc.code) if isinstance(exc, HTTPError) else str(exc)
            restrict(args,key,host,reason)
            gaps.append(reason)
    if times and "video" in durations and "audio" in durations and abs(durations["video"]-durations["audio"]) > 1500:
        missing("frames", "音画时长不符，暂停抽帧")
    elif times and "video" in durations:
        targets = [BASE/"画面"/f"{key}_{t}.jpg" for t in times]
        try:
            row["frames"] = stage(state, path, "frames", [state["video"]["sig"], times],
                                  lambda: [media.frame(video, t, p) for t, p in zip(times, targets)], targets)
        except ValueError as e:
            gaps.append(str(e))
    elif reasons:
        missing("frames", "按需画面取证："+"、".join(reasons))
    else:
        state["frames"] = {"status":"optional"}
    if not row["clips"]:
        gaps.append("缺键声候选")
    else:
        gaps.append("能量筛选不能排除人声或配乐")
    if len(refs) > 1 or any(not r["原表ID"] or not (r["versionId"] or r["configuration"]) for r in refs):
        gaps.append("型号或配置归属待核")
    gaps.append("待人工验听、同版和授权核验")
    state["review"] = dict(status="pending", reasons=gaps, notes=row["notes"])
    save(path, state)
    return row


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--fetch", choices=("audio", "video"))
    parser.add_argument("--pass2", action="store_true")
    parser.add_argument("--direct", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--pilot", type=int, choices=range(5,11))
    parser.add_argument("--plan", action="store_true")
    parser.add_argument("--browser", action="store_true", help="仅处理已归档的浏览器样本")
    args = parser.parse_args(argv)
    if args.browser and (args.direct or args.plan or args.pilot or args.fetch or args.limit):
        parser.error("浏览器归档只支持本地处理")
    if args.direct and args.pilot or args.limit and (not args.direct or args.pass2) or not 0 <= args.limit <= 10:
        parser.error("直链每批最多 10 条，平台小批请单独运行")
    if args.fetch == "video" and not args.pass2 or args.fetch == "audio" and (args.direct or args.pass2):
        parser.error("视频仅用于二轮取证，音频采集请使用平台一轮或直链 --limit")
    start = time.monotonic()
    for name in ("视频补采/字幕", "画面", "试听"):
        (BASE/name).mkdir(parents=True, exist_ok=True)
    temp = ROOT/".local/tmp"
    temp.mkdir(exist_ok=True)
    os.environ["TEMP"] = os.environ["TMP"] = str(temp)
    import_srt()
    if args.browser:
        from .browser_import import approved
        allowed = approved(BASE)
        jobs = {k:allowed[k] for k in read(BASE/"浏览器已导入.json",[]) if k in allowed}
        if not jobs:
            parser.error("暂无白名单内已导入的文件")
    elif args.pilot or args.plan:
        jobs = planning.make(BASE)
        if args.plan:
            return
        jobs = planning.pilot(jobs,args.pilot)
        save(BASE/"平台/小批.json",jobs)
    else:
        jobs = queue(read(BASE/"queue.json", mapped_samples(BASE)), read(BASE/"aliases.json", {}))
        jobs = {k.removeprefix("bili_"):v for k,v in jobs.items()}
    args.restricted = read(BASE/"restricted.json", {})
    args.rules = rules.load(BASE/"rules.json")
    args.links = catalog.links(BASE/"商品采集", args.rules["hosts"]) if args.direct else {}
    out = BASE/"浏览器" if args.browser else BASE/"直链" if args.direct else BASE/"平台" if args.pilot else BASE
    out.mkdir(exist_ok=True)
    args.out = out if args.direct else BASE
    args.stopped = read(args.out/"paused.json", {})
    if args.direct:
        jobs = {k:v["refs"] for k,v in args.links.items()}
    args.second = read(out/"pass2.json", {}) if args.pass2 else {}
    ids = {r["原表ID"] for refs in jobs.values() for r in refs if r["原表ID"]}
    ids.update(s["原表ID"] for rule in args.second.values() for s in rule.get("segments", []))
    ids.update(s["原表ID"] for rule in args.rules["videos"].values() for s in rule.get("segments", []))
    args.records = evidence.index(BASE, ids)
    if args.pass2 and (not args.second or args.second.keys()-jobs.keys()):
        parser.error("请检查 pass2.json 中的目标编号")
    rows = {}
    for key, refs in jobs.items():
        checkpoint = BASE/"cache"/key.removeprefix("bili_")/"index.json"
        if args.pass2 and key not in args.second:
            rows[key] = read(checkpoint, None)
            if not rows[key]:
                parser.error("请先完成一轮")
            continue
        row = process(key, refs, args)
        save(checkpoint, row)
        save(checkpoint.with_name(f"pass{row['passNumber']}.json"), row)
        rows[key] = row
    save(out/"复核索引.json", rows)
    save(out/"声音分类.json", list(rules.inventory(rows)))
    save(out/"待验听.json", {k:r["clips"] for k,r in rows.items() if r["clips"]})
    if args.direct:
        summary = read(out/"批次验收.json",{})
        summary.update(总链接=len(rows), 有音轨=sum("audio" in r["durations"] for r in rows.values()),
                       有切片=sum(bool(r["clips"]) for r in rows.values()),
                       时间段=sum(len(r["clips"]) for r in rows.values()),
                       独立WAV=len({c["file"] for r in rows.values() for c in r["clips"]}),
                       无音轨缓存=[k for k,r in rows.items() if "audio" not in r["durations"]],
                       有音轨无候选={k:r.get("audioQC",{}).get("reason","待核") for k,r in rows.items()
                                   if "audio" in r["durations"] and not r["clips"]},
                       验听状态="待人工验听，候选不计通过")
        save(out/"批次验收.json",summary)
    save(out/"音轨复查.json", {k:dict(时长毫秒=r["durations"]["audio"],候选数=len(r["clips"]),
        型号=[ref["型号"] for ref in r["refs"]],检测=r.get("audioQC",{}))
        for k,r in rows.items() if "audio" in r["durations"]})
    save(out/"标签.json", {k:dict(refs=r["refs"], notes=r["notes"],
                              evidence=[c for c in r["cues"] if c["tags"] or c["params"] or c["conflicts"]])
                         for k,r in rows.items()})
    save(out/"待提取.json", {k:r["url"] for k,r in rows.items() if not r["cues"] and not args.direct})
    if not args.direct:
        save(out/"浏览器待提取.json", {k:dict(url=r["url"], reason=r["gaps"],
             metadata=r.get("metadata"), refs=r["refs"], srt=k.removeprefix("bili_")+".srt")
             for k,r in rows.items() if not r["cues"]})
    save(out/"缺项.json", {k:r["gaps"] for k,r in rows.items()})
    save(out/"二轮队列.json", {k:dict(reasons=r["gaps"], blocked=r["blocked"])
                            for k,r in rows.items() if len(r["gaps"]) > 1})
    batch = [r for k,r in rows.items() if not args.pass2 or k in args.second]
    passes = {r["passNumber"] for r in batch}
    stats = dict(seconds=round(time.monotonic()-start, 3), total=len(batch),
                 passNumber=next(iter(passes)) if len(passes)==1 else "mixed",
                 cacheHitRate=sum(r["hits"] for r in batch)/len(batch) if batch else None,
                 subtitles=sum(bool(r["cues"]) for r in batch), cues=sum(len(r["cues"]) for r in batch),
                 cacheHits=sum(r["hits"] for r in batch), audio=sum("audio" in r["durations"] for r in batch),
                 candidates=len({c["file"] for r in batch for c in r["clips"]}),
                 manual=len(batch), paused={**args.stopped, **{k:v for k,v in args.restricted.items() if k in jobs}})
    attempts = [r for r in batch if r.get("attempted")]
    stats.update(probes=sum(bool(r.get("probeAttempted")) for r in batch),
                 attempted=len(attempts), success=sum("audio" in r["durations"] for r in attempts),
                 attemptedKeys=[r["key"] for r in attempts])
    stats["successRate"] = stats["success"]/len(attempts) if attempts else None
    print({k:v for k,v in stats.items() if k not in ("attemptedKeys","paused")})
    with (out/"batches.jsonl").open("a", encoding="utf8") as f:
        print(json.dumps(stats, ensure_ascii=False), file=f)


if __name__ == "__main__":
    main()
