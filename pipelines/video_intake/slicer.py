"""阶段二：只用 16 kHz 单声道做定位，所有试听片段从原音轨直接切出。"""
from bisect import bisect_left
from collections import Counter, defaultdict
from functools import cache
from itertools import groupby
import json
import math
from pathlib import Path
import re
from statistics import median, pstdev
import subprocess
from tempfile import TemporaryDirectory
import wave

from .asr import RATE, _decode_pcm, _merge, read_cues
from .catalog import load_catalog
from .download import resolve_ffmpeg, verify_audio
from .schemas import RawMeta, VoiceInfo
from .state import atomic_json
from .variants import (extract_host_board_hint, extract_switches_from_text, is_known_switch,
                       normalize_switch_name)


_CHAPTER = re.compile(r"打字|试打|声音|听感|敲击|音色|sound|typing|asmr", re.I)
_CUE = re.compile(r"打字音|听一下|来听|试听|声音测试|sound\s*test|试打", re.I)
_FPS = 100  # 每帧 10 ms。窗口、步长和最小间距都按整数帧计算。
_FRAME = RATE // _FPS
_PAD = 0.25
_MENTION_LOOKBACK = 5  # 只接受窗内或紧邻窗口的口播与规格引文。


@cache
def _catalog():
    return {p.product_id: p for p in load_catalog()}


def _cue_switch(text, hints, aliases=()):
    names = extract_switches_from_text(text, hints)
    if len(names) != 1:
        return None
    name = names[0]
    full_names = {full for short, full in aliases if short == name}
    if full_names:
        return full_names.pop() if len(full_names) == 1 else None
    # 标题卡可出现目录外新轴。口语里的孤立同音误识别（如“瓷玉轴的换色”）
    # 不可覆盖已知轴名，也不能先过滤掉其他轴再把对照表视为单轴。
    if (not hints or name in hints or is_known_switch(name)
            or any(line.strip() == name for line in text.splitlines())):
        return name
    return None


def _spec_names(row):
    name = normalize_switch_name(row.get("switch_name", ""))
    if not name:
        return []
    parts = extract_switches_from_text(name)
    return parts if len(parts) > 1 else [name]


def _timed_aliases(specs, hints):
    """只在规格原话的时间内，把与引文一致的轴名简称对齐到该条的完整版本名。"""
    for row in specs.get("variant_specs", []):
        a, b = row.get("start_sec"), row.get("end_sec")
        short = str(row.get("value", "")).strip()
        if (a is None or b is None or not 0 <= a < b or row.get("is_competitor")
                or not re.fullmatch(r"\w+轴", short) or short in hints or short not in row.get("quote", "")):
            continue
        names = _spec_names(row)
        if len(names) == 1 and names[0].endswith(short):
            yield a, b, short, names[0]


def _ocr_segments(cards, duration, hints, aliases=()):
    """同帧多行合并判定，避免把参数对照表拆成多个单轴标题。"""
    current = None
    # 分屏比较中只有明确静止的面板才可排除，旧格式和未决画面均保留。
    ordered = sorted((row for row in cards if row.get("active_panel") is not False),
                     key=lambda row: row["time_sec"])
    for time, rows in groupby(ordered, key=lambda row: row["time_sec"]):
        if not 0 <= time < duration:
            continue
        current_aliases = [(short, full) for a, b, short, full in aliases if a <= time < b]
        name = _cue_switch("\n".join(row["text"] for row in rows), hints, current_aliases)
        if not name:
            continue
        if name != current:
            if current:
                yield start, time, current, "ocr"
            start, current = time, name
        last = time
    if current:
        yield start, min(last + 35, duration), current, "ocr"


def _switch_segments(meta, cards, hints, specs):
    """按章节和画面边界分段，章节优先，同级冲突区间不定轴。"""
    chapters = []
    if meta.platform == "bilibili":
        for row in meta.chapters:
            names = extract_switches_from_text(row["title"], hints)
            if len(names) == 1 and row["start_sec"] < meta.duration_sec:
                chapters.append((row["start_sec"], min(row["end_sec"], meta.duration_sec),
                                 names[0], "chapter"))
    ocr = list(_ocr_segments(cards, meta.duration_sec, hints, list(_timed_aliases(specs, hints))))
    bounds = sorted({t for span in chapters + ocr for t in span[:2]})
    result = []
    for a, b in zip(bounds, bounds[1:]):
        for spans in (chapters, ocr):
            active = {(name, source) for x, y, name, source in spans if x <= a and b <= y}
            if active:
                break
        if len(active) == 1:
            name, source = active.pop()
            if result and result[-1][1:] == (a, name, source):
                a = result.pop()[0]
            result.append((a, b, name, source))
    return result


def _mentions(specs, cues, hints):
    """模型把标题等非时间线证据标为 0–0，只能参与整片单轴回填。"""
    for group in ("variant_specs", "classified_segments"):
        for row in specs.get(group, []):
            a, b = row.get("start_sec"), row.get("end_sec")
            if (row.get("is_competitor") or row.get("category") == "competitor_or_noise"
                    or a is None or b is None or not 0 <= a <= b or b == 0):
                continue
            text = f'{row.get("summary", "")}\n{row.get("quote", "")}'
            names = _spec_names(row) or extract_switches_from_text(text, hints)
            if len(names) == 1:
                yield a, b, names[0], "specs"
    for a, b, text in cues:
        if name := _cue_switch(text, hints):
            yield a, b, name, "subtitle"


class _Attribution:
    def __init__(self, meta, cards, specs, cues):
        products = [_catalog()[pid] for pid in meta.product_ids]
        switches = [p for p in products if p.category == "轴体"]
        self.host = extract_host_board_hint(meta, _catalog().values()) if switches else None
        # 共享素材可能同时关联多个商品。混有键盘时保留各轴供聚合时按商品筛选。
        self.targets = {normalize_switch_name(alias).casefold(): p.model_aliases[0]
                        for p in switches for alias in p.model_aliases} if len(switches) == len(products) else {}
        metadata = [normalize_switch_name(n) for n in meta.switch_hints]
        extracted = [name for row in specs.get("variant_specs", []) for name in _spec_names(row)]
        hints = list(dict.fromkeys(filter(None, metadata + extracted)))
        self.names = set(map(self._canonical, hints))
        self.fallback = "video_metadata" if any(metadata) else "specs_backfill"
        if not self.names and self.targets:
            self.names = set(self.targets.values())
            self.fallback = "video_metadata"
        self.segments = [(a, b, self._canonical(n), src)
                         for a, b, n, src in _switch_segments(meta, cards, hints, specs)]
        self.mentions = [(a, b, self._canonical(n), src)
                         for a, b, n, src in _mentions(specs, cues, hints)]
        self.multi = len({n for _, _, n, _ in self.segments}) >= 2

    def _canonical(self, name):
        return self.targets.get(name.casefold(), name)

    def regions(self):
        if not self.multi:
            return None
        regions = []
        for i, (a, b, name, source) in enumerate(self.segments):
            if self.targets and name not in self.targets.values():
                continue
            # 换轴后的第一张 OCR 卡略晚于切镜，窗口允许时在切镜前预留 0.15 秒。
            if source == "ocr" and i + 1 < len(self.segments):
                start, _, following, _ = self.segments[i + 1]
                if start == b and following != name and b - a > 3:
                    b = max(a + 3, b - 0.15)
            regions.append((a, b, name))
        return regions

    def _resolve(self, start, end):
        overlaps = set()
        for a, b, name, source in self.segments:
            if a <= start and end <= b:
                return name, "anchored", source
            if start < b and a < end:
                overlaps.add(name)
        nearby = [(n, src) for a, b, n, src in self.mentions
                  if a < end and b >= start - _MENTION_LOOKBACK]
        # 仅部分覆盖的锚点不能定轴，但可否决一个会混入其他轴的窗口。
        if nearby and len(overlaps | {n for n, _ in nearby}) == 1:
            name, source = nearby[0]
            return name, "anchored", source
        if len(self.names | overlaps | {n for n, _ in nearby}) > 1:
            return None, "multi_switch_ambiguous", "none"
        if len(self.names) == 1:
            return next(iter(self.names)), "single_switch", self.fallback
        return None, "unattributed", "none"

    def annotate(self, window):
        name, status, source = self._resolve(window["start_sec"], window["end_sec"])
        if name and self.targets and name not in self.targets.values():
            status = "other_switch"
        window.update(attributed_switch=name, attribution_status=status,
                      attribution_source=source, host_board_hint=self.host)


def _gaps(speech, music, duration):
    blocked = _merge([(a - _PAD, b + _PAD) for a, b in [*speech, *music]], duration)
    left = 0
    for start, end in [*blocked, (duration, duration)]:
        right = math.floor(start * _FPS + 1e-8)
        if right - left >= 300:
            yield left, right
        left = math.ceil(end * _FPS - 1e-8)


def _priorities(chapters, cues, speech, duration):
    for chapter in chapters:
        if _CHAPTER.search(chapter["title"]):
            yield chapter["start_sec"], chapter["end_sec"], "chapter"
    for _, end, text in cues:
        if _CUE.search(text):
            next_speech = next((a for a, _ in speech if a >= end), duration)
            yield end, min(end + 30, next_speech), "cue"


def _envelope(samples, left, right):
    """每个净空只分析一次。帧能量、差分能量、峰值可供全部滑窗复用。"""
    energy, high, peaks = [], [], []
    for i in range(left * _FRAME, right * _FRAME, _FRAME):
        frame = samples[i:i + _FRAME]
        total = difference = peak = 0.0
        prev = frame[0]
        for x in frame:
            total += x * x
            d = x - prev
            difference += d * d
            prev = x
            if abs(x) > peak:
                peak = abs(x)
        energy.append(total / _FRAME)
        high.append(difference / _FRAME)
        peaks.append(peak)
    return energy, high, peaks


def _onsets(energy, high):
    """以附近 0.6 秒的低四分位为底噪，保留快速上升且有高频分量的局部峰。"""
    hits = []
    for i in range(1, len(energy) - 1):
        power = energy[i]
        if power <= energy[i - 1] or power < energy[i + 1] or high[i] < power * 0.06:
            continue
        local = sorted(energy[max(0, i - 30):i + 30])
        floor = max(1e-7, local[len(local) // 4])
        if power < 5 * floor or power < 3 * min(energy[max(0, i - 3):i]):
            continue
        # 60 ms 内的回响视为同一次敲击，保留更强的峰。
        if hits and i - hits[-1] < 6:
            if power > energy[hits[-1]]:
                hits[-1] = i
        else:
            hits.append(i)
    return hits


def _score(energy, high, peaks, hits, start, stop, *, anchored_typing=False):
    count = len(hits)
    length = stop - start
    rate = count * _FPS / length
    if count < 6 or not 1.5 <= rate <= 15:
        return None
    intervals = [b - a for a, b in zip(hits, hits[1:])]
    if max(hits[0] - start, stop - hits[-1], *intervals) > length / 3:
        return None
    peak = max(peaks[start:stop])
    mean = sum(energy[start:stop]) / length
    if peak >= 0.99 or peak < 0.005 or peak * peak < 16 * mean:
        return None
    floor = max(1e-9, sorted(energy[start:stop])[length // 5])
    # 防止拆包装、摩擦夹杂几次碰撞被当作键音。以中位敲击能量衡量信噪比，
    # 底噪高于 -49 dBFS 时加严。密集键音的间隙很短，低噪时允许较弱瞬态。
    typical = median(energy[i] for i in hits)
    contrast = 10 * math.log10(typical / floor)
    # 有分轴时间证据的纯试打中，低电平静音轴的回弹偶尔比按下尖锐。
    # 限于底噪低于 -55 dBFS、中位起音低于 -40 dBFS 且每秒至少三次的连续敲击。
    quiet = anchored_typing and floor < 10 ** -5.5 and typical < 1e-4 and rate >= 3
    min_contrast = 19 if floor >= 10 ** -4.9 else (13 if rate >= 6 or quiet else 16)
    if contrast < min_contrast:
        return None
    tones = [10 * math.log10(high[i] / energy[i]) for i in hits]
    spread = pstdev(tones)
    if quiet and spread > 3.4:
        # 用中位绝对偏差估计离散度。超过 20% 的敲击偏离中位音色 6 dB 仍拒收。
        center = median(tones)
        deviations = [abs(t - center) for t in tones]
        if sum(d > 6 for d in deviations) * 5 <= count:
            spread = 1.4826 * median(deviations)
    if max(energy[i] for i in hits) > 20 * typical or spread > 3.4:
        return None
    power = sum(energy[i] for i in hits)
    clarity_db = 10 * math.log10(power / count / floor)
    brightness = sum(high[i] for i in hits) / power
    if clarity_db < 9 or brightness < 0.09:
        return None
    average = sum(intervals) / len(intervals)
    variation = math.sqrt(sum((x / average - 1) ** 2 for x in intervals) / len(intervals))
    return (30 * min(1, clarity_db / 30) + 20 / (1 + variation)
            + 15 * min(1, brightness) + 15 * (1 - min(1, floor / mean))
            + 15 * min(1, rate / 7) - 10 * (hits[0] - start + stop - hits[-1]) / length)


def _regions(gaps, segments):
    """先取净空与锚点的交集再滑窗，保住不足 4.5 秒的短轴段。"""
    for left, right in gaps:
        if segments is None:
            yield left, right, None
            continue
        for a, b, name in segments:
            start = max(left, math.ceil(a * _FPS - 1e-8))
            stop = min(right, math.floor(b * _FPS + 1e-8))
            if stop - start >= 300:
                yield start, stop, name


def _candidates(samples, left, right, priorities, multi, typing):
    energy, high, peaks = _envelope(samples, left, right)
    hits = _onsets(energy, high)
    width = right - left
    lengths = [min(450, width)]
    if multi:
        # 短促对比里 4.5 秒窗可能包含换轴声或削波，以相同质量门槛再查短窗。
        lengths.extend(n for n in (400, 350, 300) if n < lengths[0])
    for length in lengths:
        for start in range(0, width - length + 1, 50):
            stop = start + length
            inside = hits[bisect_left(hits, start):bisect_left(hits, stop)]
            score = _score(energy, high, peaks, inside, start, stop, anchored_typing=multi and typing)
            if score is None:
                continue
            a, b = (left + start) / _FPS, (left + stop) / _FPS
            hint = next((src for x, y, src in priorities if x <= a and b <= y), "acoustic")
            yield dict(start_sec=a, end_sec=b, onset_count=len(inside),
                       source_hint=hint, score=round(score + (10 if hint != "acoustic" else 0), 3))


def select_windows(samples, speech=(), music=(), chapters=(), cues=(), *, limit=3, segments=None, typing=False):
    """在净空内按 0.5 秒步长滑动，短净空缩至最短 3 秒。章节和口播仅加分。"""
    duration = len(samples) / RATE
    # 原生 CC 可能在人声检测结束后仍有口播，按两者并集避让。
    speech = _merge([(a, b) for a, b in speech] + [(a, b) for a, b, _ in cues], duration)
    priorities = list(_priorities(chapters, cues, speech, duration))
    candidates = []
    for left, right, name in _regions(_gaps(speech, music, duration), segments):
        for item in _candidates(samples, left, right, priorities, segments is not None, typing):
            candidates.append((name, item))
    selected = defaultdict(list)
    result = []
    for name, item in sorted(candidates, key=lambda pair: -pair[1]["score"]):
        if len(selected[name]) == limit:
            continue
        if all(item["end_sec"] + 0.5 <= other["start_sec"]
               or other["end_sec"] + 0.5 <= item["start_sec"] for other in selected[name]):
            selected[name].append(item)
            result.append(item)
    return result


def _cut(source, audio, window, work, rank):
    # verify_audio 的原料契约要求文件名为 audio.*，验完才赋予试听编号。
    path = work / "audio.wav"
    start = window["start_sec"]
    length = window["end_sec"] - start
    # 按解码后的原采样点截取，避免 AAC 时间戳取整把 3 秒窗截短一帧。
    first = round(start * audio.sample_rate)
    stop = round(window["end_sec"] * audio.sample_rate)
    subprocess.run([resolve_ffmpeg(), "-nostdin", "-v", "error", "-xerror",
                    "-protocol_whitelist", "file,pipe", "-i", str(source), "-map", "0:a:0", "-vn",
                    "-af", f"atrim=start_sample={first}:end_sample={stop}", "-c:a", "pcm_s16le", str(path)],
                   capture_output=True, check=True, timeout=120)
    output = verify_audio(path)
    if (output.sample_rate != audio.sample_rate or output.channels != audio.channels
            or not 3 <= output.duration_sec <= 6 or abs(output.duration_sec - length) > 0.02):
        raise ValueError("试听片段采样率、声道或时长不符")
    # 单声道降采样可能掩盖某一原声道的削波，再按最终 PCM 复核峰值。
    with wave.open(str(path)) as wav:
        pcm = memoryview(wav.readframes(wav.getnframes())).cast("h")
        peak = max(max(pcm), -min(pcm)) / 32768
    if peak >= 0.99 or not peak:
        path.unlink()
        return None
    file = f"clip_{rank:02d}.wav"
    path.replace(work / file)
    return dict(window, rank=rank, file=file, duration_sec=output.duration_sec,
                sample_rate=output.sample_rate, channels=output.channels, sha256=output.sha256,
                peak_db=round(20 * math.log10(peak), 3))


def slice_asset(config, asset):
    key = asset["platform"], asset["source_id"]
    directory = config.asset_dir(*key)
    meta = RawMeta.from_json((directory / "meta.json").read_text("utf-8"))
    if meta.key != key:
        raise ValueError("原料与索引不符")
    voice = VoiceInfo.from_json((directory / meta.voice_file).read_text("utf-8"))
    source = directory / meta.audio.file
    cues = read_cues(directory / "timeline.srt")
    ocr = directory / "ocr_cards.json"
    specs = config.specs_dir(*key) / "extracted.json"
    attribution = _Attribution(meta, json.loads(ocr.read_text("utf-8")) if ocr.is_file() else [],
                               json.loads(specs.read_text("utf-8")) if specs.is_file() else {}, cues)
    # 额外候选仅在原声道复核发现削波时补位，避免反复试切同一过载区间。
    pcm = _decode_pcm(source, stereo_average=meta.audio.channels == 2)
    limit = 2 if attribution.multi else 3
    windows = select_windows(pcm, voice.voice_spans, voice.bgm_spans,
                             meta.chapters, cues, limit=limit * 3, segments=attribution.regions(),
                             typing=meta.video_type == "typing")
    target = config.clips_dir(*key)
    target.mkdir(parents=True, exist_ok=True)
    clips = []
    counts = Counter()
    with TemporaryDirectory(dir=target) as tmp:
        work = Path(tmp)
        for window in windows:
            attribution.annotate(window)
            group = window["attributed_switch"] if attribution.multi else None
            if counts[group] == limit:
                continue
            clip = _cut(source, meta.audio, window, work, len(clips) + 1)
            if clip:
                clips.append(clip)
                counts[group] += 1
        manifest = dict(schema_version="v3.2", platform=meta.platform, source_id=meta.source_id,
                        product_ids=meta.product_ids, source_audio_sample_rate=meta.audio.sample_rate,
                        switch_hints=meta.switch_hints, color_hints=meta.color_hints, clips=clips)
        for clip in clips:
            (work / clip["file"]).replace(target / clip["file"])
        atomic_json(target / "clips.json", manifest)
        for old in target.glob("clip_*.wav"):
            if (match := re.fullmatch(r"clip_(\d{2,})\.wav", old.name)) and int(match[1]) > len(clips):
                old.unlink(missing_ok=True)
    return manifest
