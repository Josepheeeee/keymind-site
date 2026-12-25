"""纯离线规则。时间统一用整数毫秒，区间左闭右开。"""
import hashlib
import json
import math
import re
import wave
from array import array
from datetime import datetime, timezone
from . import rules
from urllib.parse import urlsplit, parse_qs

TRACKS = "video audio subtitle frames slicing extraction review".split()
BV = r"BV[0-9A-Za-z]{10}"
STAMP = r"\d{2}:[0-5]\d:[0-5]\d,\d{3}"
GUIDE = re.compile("听听|试听|打字|敲击|声音展示|键声|裸按|上机|试打|听一下")
PARAM = re.compile(r"(\d+(?:\.\d+)?)\s*(mm|毫米|gf|克|g|元|Hz|%)", re.I)


def platform_key(row, aliases):
    url = urlsplit(row.get("url", ""))
    query = parse_qs(url.query)
    host = (url.hostname or "").removeprefix("www.")
    if host in {"youtube.com", "m.youtube.com", "youtu.be", "youtube-nocookie.com"}:
        path = url.path.strip("/")
        vid = (path if host == "youtu.be" else query.get("v", [""])[0] if path == "watch"
               else re.sub(r"^(?:embed/)?(?:shorts/|live/|embed/)", "", path))
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
            raise ValueError("无法解析 YouTube 编号")
        return "yt_"+vid
    if host and host not in {"bilibili.com", "m.bilibili.com"}:
        raise ValueError("不支持的平台")
    vid = row.get("id") or url.path.rstrip("/").split("/")[-1]
    vid = aliases.get(vid, vid)
    part = int(row.get("p") or query.get("p", [1])[0])
    if not re.fullmatch(BV, vid) or part < 1:
        raise ValueError("需要已核对的 AV/BV 映射和正整数分 P")
    return f"bili_{vid}_p{part}"


def queue(rows, aliases):
    groups = {}
    for row in rows:
        key = platform_key(row, aliases)
        ref = {k: row.get(k, "") for k in ("原表ID", "versionId", "configuration", "品类",
                                           "品牌", "型号", "方式", "键位", "授权状态")}
        for field in ("核验状态","表","标题","细分","priority","类型","来源ID"):
            if field in row:
                ref[field] = row[field]
        if row.get("表") in ("09","14"):
            ref.update(versionId="", configuration="")
        refs = groups.setdefault(key, [])
        if ref not in refs:
            refs.append(ref)
    return groups


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(path)


def stage(state, path, name, inputs, work, outputs=()):
    def files(result):
        return outputs(result) if callable(outputs) else outputs
    sig = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()
    prev = state.get(name, {})
    if (prev.get("status") == "ok" and prev.get("sig") == sig
            and all(p.is_file() and digest(p) == prev["files"].get(str(p)) for p in files(prev["result"]))):
        return prev["result"]
    item = state[name] = dict(status="running", sig=sig, attempts=prev.get("attempts", 0)+1)
    item["updated"] = datetime.now(timezone.utc).isoformat()
    save(path, state)
    try:
        result = work()
        item.update(status="ok", result=result, files={str(p): digest(p) for p in files(result)})
        return result
    except Exception as exc:
        item.update(status="failed", reason=str(exc))
        raise
    finally:
        save(path, state)


def ms(stamp):
    h, m, s, t = map(int, re.split("[:,]", stamp))
    return ((h*60+m)*60+s)*1000+t


def parse(text, duration=None):
    cues = []
    for block in re.split(r"\n[ \t]*\n+", text.lstrip("\ufeff").replace("\r\n", "\n").strip()):
        lines = block.split("\n")
        if len(lines) < 3 or not lines[0].isdigit() or not "".join(lines[2:]).strip():
            raise ValueError("SRT 块不完整")
        match = re.fullmatch(f"({STAMP})\\s+-->\\s+({STAMP})", lines[1].strip())
        if not match:
            raise ValueError("时间码错误 " + lines[0])
        a, b = map(ms, match.groups())
        if a >= b or (cues and a < cues[-1]["end"]) or (duration and b > duration):
            raise ValueError("时间倒序、重叠或越界 " + lines[0])
        cues.append(dict(start=a, end=b, text="\n".join(lines[2:])))
    return cues


def extract(cues, config=None):
    config = config or rules.load()
    alternatives = {k.lower():v for k,v in config["suspects"].items()}
    suspect = rules.terms(alternatives)
    tag = rules.terms(config["tags"])
    rows = []
    for c in cues:
        text = c["text"]
        conflicts = suspect.findall(text)
        rows.append(dict(c, tags=tag.findall(text), params=PARAM.findall(text),
                         conflicts=conflicts,
                         unverified=[alternatives[v.lower()] for v in conflicts]))
    return rows


def asr_intervals(path, duration):
    """接收本机离线 ASR 的毫秒区间。只返回避让边界，辅助参数线索单独保存。"""
    data = json.loads(path.read_text("utf-8-sig"))
    if not isinstance(data,dict) or data.get("source") != "asr_aux" or not isinstance(data.get("segments"),list):
        raise ValueError("辅助时间轴必须标记 asr_aux")
    intervals = []
    for item in data["segments"]:
        if not isinstance(item,dict):
            raise ValueError("辅助时间段格式错误")
        a, b = item.get("start"), item.get("end")
        if type(a) is not int or type(b) is not int or not 0 <= a < b <= duration:
            raise ValueError("辅助时间段越界或倒序")
        intervals.append((a,b))
    return sorted(intervals)


def windows(cues, duration, blocked=(), second=False):
    # 先合并禁区，再从补集取窗，复筛也不允许跨口播。
    intervals = [(c["start"], c["end"]) for c in cues] + list(blocked)
    start = 0
    for a, b in sorted(intervals + [(duration, duration)]):
        left, right = start+250, min(a, duration)-250
        context = [c for c in cues if c["end"] <= start][-3:]
        guided = any(GUIDE.search(c["text"]) for c in context)
        if right-left >= 3000 and (second or guided or (cues and right-left >= 6000)):
            yield left, right, context, "tail" if a == duration else "gap"
        start = max(start, b)


def inspect_wav(path):
    with wave.open(str(path)) as w:
        n = w.getnframes()
        if w.getsampwidth() != 2 or n == 0 or w.getframerate() < 1000:
            raise ValueError("需要非空 PCM16")
        w.setpos(n-1)
        if len(w.readframes(1)) != 2*w.getnchannels():
            raise ValueError("WAV 截断")
        return n*1000//w.getframerate()


def levels_for(raw, rate, channels):
    samples = array("h", raw)
    step = rate*channels//20
    return [math.sqrt(sum(v*v for v in samples[i:i+step])/step)
            for i in range(0, len(samples)-step+1, step)]


def attack_count(levels, threshold, previous=0):
    median = sorted(levels)[len(levels)//2]
    return sum(v >= max(threshold, 1.6*median, 1.7*prev)
               for prev, v in zip([previous]+levels, levels))


def active(raw, rate, channels, threshold, previous=0):
    levels = levels_for(raw,rate,channels)
    if not levels or threshold <= 0:
        return False
    samples = array("h", raw)
    # 排除孤立碰麦、持续高能和削波。短时能量突升仅为键声线索。
    attacks = attack_count(levels,threshold,previous)
    return (sum(v >= threshold for v in levels) >= len(levels)*0.08
            and attacks >= max(3, len(levels)//25)
            and sum(abs(v) >= 32760 for v in samples) < len(samples)*0.01)


def pieces(left, right, segments):
    edges = {v for s in segments for v in (s["start"], s["end"]) if left < v < right}
    for end in sorted(edges | {right}):
        binding = next((s for s in segments if s["start"] <= left and end <= s["end"]), None)
        while end-left >= 3000:
            # 尾部能凑够两段时留足 3 秒，避免 6–8 秒只取前 5 秒。
            remaining = end-left
            length = remaining-3000 if 6000 <= remaining < 8000 else min(5000, remaining)
            yield left, left+length, binding
            left += length
        left = end


def scan(path, cues, blocked=(), second=False, threshold=100, segments=(),
        standalone=False, diagnostics=None):
    rules.validate({"segments": segments})
    report = diagnostics if diagnostics is not None else {}
    clips = []
    with wave.open(str(path)) as w:
        rate, channels = w.getframerate(), w.getnchannels()
        duration = inspect_wav(path)
        whole = len(segments)==1 and segments[0]["start"]==0 and segments[0]["end"]==duration
        free = not (cues or blocked) and (not segments or whole)
        short = standalone and free and 2000 <= duration <= 10000
        report.update(short=short, threshold=threshold)

        def emit(a,b,context,kind,binding,previous=0,retry=False):
            if whole:
                binding=segments[0]
            if segments and not binding:
                return
            start = a*rate//1000
            end = w.getnframes() if b==duration else b*rate//1000
            w.setpos(start)
            raw = w.readframes(end-start)
            if not active(raw, rate, channels, threshold, previous):
                return
            key = hashlib.sha256(f"{rate}/{channels}/".encode()+raw).hexdigest()
            levels = levels_for(raw,rate,channels)
            attacks = attack_count(levels,threshold,previous)
            density = attacks*1000/(b-a)
            score = round(min(density,6) + min(b-a,5000)/5000,3)
            clips.append(dict(start=a,end=b,file=key+".wav",context=context,kind=kind,
                              binding=binding,retry=retry,score=score))

        if short:
            boundaries = [0,duration] if duration<=8000 else [0,duration//2,duration]
            for a,b in zip(boundaries,boundaries[1:]):
                emit(a,b,[],"standalone",None)
        else:
            for left, right, context, kind in windows(cues, duration, blocked, second):
                for a, b, binding in pieces(left, right, segments):
                    emit(a,b,context,kind,binding)
        if not clips:
            report["reason"] = "没有合格窗口"
        # 仅对无任何避让或绑定边界的零命中轨复查。沿用原阈值，避免把窗首当作突升。
        if not clips and free and second and duration>=2000:
            w.rewind()
            levels = []
            silent = True
            while raw := w.readframes(rate*10):
                silent = silent and not raw.strip(b"\x00")
                levels.extend(levels_for(raw,rate,channels))
            if silent:
                report["reason"] = "全轨数字静音"
                return clips
            report.update(peakRms=round(max(levels),2), maxAttacks=0)
            if duration>=3500 and not short:
                best_end = 0
                for i in range(5,len(levels)-64,5):
                    a = i*50
                    count = attack_count(levels[i:i+60],threshold,levels[i-1])
                    report["maxAttacks"] = max(report["maxAttacks"],count)
                    if a>=best_end and count>=3:
                        emit(a,a+3000,[],"rescan",None,levels[i-1],True)
                        if clips and clips[-1]["start"]==a:
                            best_end = a+3000
                if clips:
                    report["reason"] = "短窗复查候选，须人工验听"
                elif report["maxAttacks"]<3:
                    report["reason"] = "突升不足"
                else:
                    report["reason"] = "能量占比或削波未通过"
            elif short:
                report["reason"] = "短试听未通过能量检测"
    return clips


def choose(candidates):
    """同一原表ID在整个批次最多三段，优先不同配置、不同源及分散时间点。"""
    selected={}
    seen=set()
    for key,c in sorted(candidates,key=lambda item:(-item[1]["score"],item[0],item[1]["start"])):
        ref=c.get("binding") or {}
        pid=ref.get("原表ID")
        if not pid or not ref.get("方式") or not ref.get("configuration"):
            continue
        if not ref["start"]<=c["start"]<c["end"]<=ref["end"]:
            raise ValueError("切片越过已绑定区间")
        if c["file"] in seen:
            continue
        group=selected.setdefault(pid,[])
        group.append((key,c))
    for pid,group in sorted(selected.items()):
        used=[]
        for _ in range(3):
            def priority(item):
                key,c=item
                distance=min((abs(c["start"]-v["start"]) for k,v in used if k==key),default=30000)
                novel=all(c["binding"]["configuration"]!=v["binding"]["configuration"] for _,v in used)
                return novel,min(distance,30000)//10000,c["score"]
            options=[item for item in group if item[1]["file"] not in seen]
            if not options:
                break
            key,c=max(options,key=priority)
            used.append((key,c))
            seen.add(c["file"])
            yield key,c


def materialize(path,folder,clip):
    """只有复核过归属和排名的片段允许写盘，始终复核源 PCM。"""
    ref=clip.get("binding")
    if (not ref or not ref.get("原表ID") or not ref.get("configuration") or not ref.get("方式")
            or not ref["start"]<=clip["start"]<clip["end"]<=ref["end"]):
        raise ValueError("不能输出无主或跨区间 WAV")
    with wave.open(str(path)) as src:
        rate,ch=src.getframerate(),src.getnchannels()
        start=clip["start"]*rate//1000
        end=clip["end"]*rate//1000
        if clip["end"]==src.getnframes()*1000//rate:
            end=src.getnframes()
        src.setpos(start)
        raw=src.readframes(end-start)
        name=hashlib.sha256(f"{rate}/{ch}/".encode()+raw).hexdigest()+".wav"
        if clip["file"]!=name:
            raise ValueError("源音轨与选片不一致")
        folder.mkdir(parents=True,exist_ok=True)
        target=folder/name
        if target.exists():
            with wave.open(str(target)) as old:
                if (old.getframerate()!=rate or old.getnchannels()!=ch or old.getsampwidth()!=2
                        or old.readframes(old.getnframes())!=raw):
                    raise ValueError("已有 WAV 冲突")
        else:
            tmp=target.with_suffix(".part")
            try:
                with wave.open(str(tmp),"wb") as out:
                    out.setparams(src.getparams())
                    out.writeframes(raw)
                tmp.replace(target)
            finally:
                tmp.unlink(missing_ok=True)
        return target
