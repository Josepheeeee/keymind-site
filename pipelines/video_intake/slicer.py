"""阶段二：只用 16 kHz 单声道做定位，所有试听片段从原音轨直接切出。"""
from bisect import bisect_left
import math
from pathlib import Path
import re
from statistics import median, pstdev
import subprocess
from tempfile import TemporaryDirectory
import wave

from .asr import RATE, _decode_pcm, _merge, read_cues
from .download import resolve_ffmpeg, verify_audio
from .schemas import RawMeta, VoiceInfo
from .state import atomic_json


_CHAPTER = re.compile(r"打字|试打|声音|听感|敲击|音色|sound|typing|asmr", re.I)
_CUE = re.compile(r"打字音|听一下|来听|试听|声音测试|sound\s*test|试打", re.I)
_FPS = 100  # 每帧 10 ms。窗口、步长和最小间距都按整数帧计算。
_FRAME = RATE // _FPS
_PAD = 0.25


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


def _score(energy, high, peaks, hits, start, stop):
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
    min_contrast = 19 if floor >= 10 ** -4.9 else (13 if rate >= 6 else 16)
    if contrast < min_contrast:
        return None
    if (max(energy[i] for i in hits) > 20 * typical or
            pstdev(10 * math.log10(high[i] / energy[i]) for i in hits) > 3.4):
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


def select_windows(samples, speech=(), music=(), chapters=(), cues=(), *, limit=3):
    """在净空内按 0.5 秒步长滑动，短净空缩至最短 3 秒。章节和口播仅加分。"""
    duration = len(samples) / RATE
    # 原生 CC 可能在人声检测结束后仍有口播，按两者并集避让。
    speech = _merge([(a, b) for a, b in speech] + [(a, b) for a, b, _ in cues], duration)
    priorities = list(_priorities(chapters, cues, speech, duration))
    candidates = []
    for left, right in _gaps(speech, music, duration):
        energy, high, peaks = _envelope(samples, left, right)
        hits = _onsets(energy, high)
        length = min(450, right - left)
        for start in range(0, right - left - length + 1, 50):
            stop = start + length
            inside = hits[bisect_left(hits, start):bisect_left(hits, stop)]
            score = _score(energy, high, peaks, inside, start, stop)
            if score is None:
                continue
            a, b = (left + start) / _FPS, (left + stop) / _FPS
            hint = next((name for x, y, name in priorities if x <= a and b <= y), "acoustic")
            candidates.append(dict(start_sec=a, end_sec=b, onset_count=len(inside),
                                   source_hint=hint, score=round(score + (10 if hint != "acoustic" else 0), 3)))
    selected = []
    for item in sorted(candidates, key=lambda c: -c["score"]):
        if all(item["end_sec"] + 0.5 <= other["start_sec"]
               or other["end_sec"] + 0.5 <= item["start_sec"] for other in selected):
            selected.append(item)
            if len(selected) == limit:
                break
    return selected


def _cut(source, audio, window, work, rank):
    # verify_audio 的原料契约要求文件名为 audio.*，验完才赋予试听编号。
    path = work / "audio.wav"
    start = window["start_sec"]
    length = window["end_sec"] - start
    subprocess.run([resolve_ffmpeg(), "-nostdin", "-v", "error", "-xerror",
                    "-protocol_whitelist", "file,pipe", "-ss", f"{start:.2f}", "-i", str(source),
                    "-t", f"{length:.2f}", "-map", "0:a:0", "-vn", "-c:a", "pcm_s16le", str(path)],
                   capture_output=True, check=True, timeout=120)
    output = verify_audio(path)
    if (output.sample_rate != audio.sample_rate or output.channels != audio.channels
            or not 3 <= output.duration_sec <= 6.2 or abs(output.duration_sec - length) > 0.02):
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
    # 额外候选仅在原声道复核发现削波时补位，避免反复试切同一过载区间。
    pcm = _decode_pcm(source, stereo_average=meta.audio.channels == 2)
    windows = select_windows(pcm, voice.voice_spans, voice.bgm_spans,
                             meta.chapters, read_cues(directory / "timeline.srt"), limit=9)
    target = config.clips_dir(*key)
    target.mkdir(parents=True, exist_ok=True)
    clips = []
    with TemporaryDirectory(dir=target) as tmp:
        work = Path(tmp)
        for window in windows:
            clip = _cut(source, meta.audio, window, work, len(clips) + 1)
            if clip:
                clips.append(clip)
            if len(clips) == 3:
                break
        manifest = dict(schema_version="v3.2", platform=meta.platform, source_id=meta.source_id,
                        product_ids=meta.product_ids, source_audio_sample_rate=meta.audio.sample_rate,
                        switch_hints=meta.switch_hints, color_hints=meta.color_hints, clips=clips)
        for clip in clips:
            (work / clip["file"]).replace(target / clip["file"])
        atomic_json(target / "clips.json", manifest)
        for rank in range(len(clips) + 1, 4):
            (target / f"clip_{rank:02d}.wav").unlink(missing_ok=True)
    return manifest
