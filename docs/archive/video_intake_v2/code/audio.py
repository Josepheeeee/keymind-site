"""16 kHz 单声道，Silero 连续状态，SenseVoice 只处理人声。"""
import subprocess
import wave
from bisect import bisect_right
from functools import lru_cache
from math import ceil
import numpy as np
from .source import ROOT

RATE = 16000
MODELS = ROOT / "runtime"


def ffmpeg(path, *args):
    import imageio_ffmpeg
    return subprocess.check_output([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-xerror",
                                    "-i", str(path), *args, "pipe:1"])


def decode(path):
    raw = ffmpeg(path, "-vn", "-ac", "1", "-ar", str(RATE), "-f", "s16le")
    return np.frombuffer(raw, "<i2")


@lru_cache
def vad():
    import onnxruntime as ort
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    return ort.InferenceSession(str(MODELS / "vad/silero_vad/data/silero_vad.onnx"), options)


def speech(samples):
    state = np.zeros((2, 1, 128), np.float32)
    block = np.zeros((1, 64 + 512), np.float32)
    rate = np.array(RATE, np.int64)
    model = vad()
    spans = []
    for i in range(0, len(samples), 512):
        # Silero 需要前 64 个采样点作上下文，仅末帧不足时补零。
        frame = samples[i:i+512]
        block[0, :64] = block[0, -64:]
        np.divide(frame, 32768, out=block[0, 64:64+len(frame)])
        if len(frame) < 512:
            block[0, 64+len(frame):] = 0
        prob, state = model.run(None, {"input": block, "sr": rate, "state": state})
        if prob.item() >= .25:
            a, b = max(0, i/RATE-.25), min(len(samples)/RATE, (i+512)/RATE+.25)
            if spans and spans[-1][1] >= a:
                spans[-1] = spans[-1][0], b
            else:
                spans.append((a, b))
    return spans


@lru_cache
def recognizer():
    import sherpa_onnx
    folder = MODELS / "sensevoice"
    return sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=str(folder / "model.int8.onnx"), tokens=str(folder / "tokens.txt"),
        num_threads=2, use_itn=True)


def transcribe(samples, spans):
    rows = []
    for a, end in spans:
        while a < end:
            b = min(end, a+20)
            engine = recognizer()
            stream = engine.create_stream()
            stream.accept_waveform(RATE, samples[int(a*RATE):int(b*RATE)].astype(np.float32)/32768)
            engine.decode_stream(stream)
            if text := stream.result.text.strip():
                rows.append((a, b, text))
            a = b
    return rows


@lru_cache
def _ocr():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)


def _card_ranges(intervals):
    """每秒中心采样，区间左闭右开。合并重叠请求，保持全片时间坐标。"""
    # 无试听提示且没有显式区间时，保持全片 OCR 兼容。
    if intervals is None:
        return [(0, None)]
    ranges = []
    for a, b in sorted(intervals):
        first, stop = max(0, ceil(a-.5)), ceil(b-.5)
        if first >= stop:
            continue
        if ranges and first <= ranges[-1][1]:
            ranges[-1] = ranges[-1][0], max(stop, ranges[-1][1])
        else:
            ranges.append((first, stop))
    return ranges


def cards(path, index, rows, intervals=None):
    """按给定区间定位视频，仅在内存识别参数卡，不保存帧。"""
    from .source import SOUND
    import imageio_ffmpeg
    if intervals is None:
        intervals = [(b-4, b+26) for _, b, s in rows if SOUND.search(s)] or None
    for first, stop in _card_ranges(intervals):
        limit = ["-frames:v", str(stop-first)] if stop is not None else []
        cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-xerror", "-ss", str(first),
               "-i", str(path), "-an", *limit,
               "-vf", "fps=1:start_time=0,scale=800:450", "-pix_fmt", "bgr24", "-f", "rawvideo", "pipe:1"]
        with subprocess.Popen(cmd, stdout=subprocess.PIPE) as process:
            t = first + .5
            try:
                while raw := process.stdout.read(800*450*3):
                    result, _ = _ocr()(np.frombuffer(raw, np.uint8).reshape(450, 800, 3))
                    text = " ".join(row[1] for row in result or [] if row[2] >= .85)
                    if index.ids(text):
                        yield t, text
                    t += 1
            except BaseException:
                process.terminate()
                raise
        if process.returncode:
            raise RuntimeError("参数卡解码失败")


LENGTH = 2 * RATE
FRAME = RATE // 100
TAPER = np.hanning(FRAME)


def _looped(frames):
    """检测重复的节拍包络，覆盖有切分音、并非等间距的循环。"""
    envelope = np.sqrt(np.mean(frames.reshape(-1, 16)**2, axis=1))
    envelope -= envelope.mean()
    corr = np.fft.irfft(abs(np.fft.rfft(envelope, n=4000))**2)
    energy = np.r_[0, np.cumsum(envelope**2)]
    lags = np.arange(100, 1001)
    norm = np.sqrt(energy[-1-lags] * (energy[-1]-energy[lags]))
    return np.any(corr[lags] > .85 * np.maximum(1, norm))


def sustained_tones(clip):
    """统计持续窄带峰。每 10 ms 移动一次 50 ms 窗，避免只检查击键的起音。"""
    frames = np.lib.stride_tricks.sliding_window_view(clip, 5*FRAME)[::FRAME]
    spec = np.abs(np.fft.rfft(frames*np.hanning(5*FRAME), axis=1))**2
    band = spec[:, 5:170]  # 100–3400 Hz，不把直流和工频当作乐音
    peaks = ((band[:,1:-1] > band[:,:-2]) & (band[:,1:-1] > band[:,2:])
             & (band[:,1:-1] > 10*spec.mean(axis=1, keepdims=True)))
    sums = np.cumsum(peaks,axis=0)
    stable = ((sums[12:]-sums[:-12]) >= 8).sum(axis=1)
    return float(np.mean(stable >= 1)), float(np.mean(stable >= 2))


def metrics(clip):
    """评估两秒单声道 PCM。人声和归属边界由 select 的输入另行约束。"""
    if len(clip) != LENGTH:
        raise ValueError("声学检测需要完整两秒")
    frames = clip.astype(float).reshape(-1, FRAME)
    power = np.sqrt((frames ** 2).mean(axis=1))
    peak = int(np.abs(frames).max())
    rms = np.sqrt(np.mean(power ** 2))
    result = dict(peak=peak, rms_dbfs=round(float(20 * np.log10(max(rms, 1e-6)/32768)), 2),
                  hits=0, broadband_hits=0, tonal_ratio=None, sustained=None, accepted=False)
    if not 500 <= peak < 32760 or rms < 40:
        return result
    # 保留原有 10 ms 能量突升、间隔、最少/最多击数与时间跨度要求。
    floor = np.median(power)
    peaks = np.flatnonzero((power[1:] > 2.4*(power[:-1]+5)) &
                           (power[1:] > max(100, floor*2))) + 1
    if not len(peaks):
        return result
    hits = peaks[np.r_[True, np.diff(peaks) >= 4]]
    result["hits"] = len(hits)
    if not 5 <= len(hits) <= 28 or hits[-1] - hits[0] <= 100:
        return result

    # 仅有音量突升不够。要求多个具有高频分量、非窄带、非单样本毛刺的短促冲击。
    pulses = frames[hits]
    spectrum = np.abs(np.fft.rfft(pulses * TAPER, axis=1)) ** 2
    fraction = spectrum / np.maximum(1, spectrum.sum(axis=1, keepdims=True))
    heights = np.abs(pulses).max(axis=1)
    crest = heights / power[hits]
    tonal = fraction.max(axis=1) > .45
    broad = ((fraction[:, 20:].sum(axis=1) >= .08) & (fraction[:, :3].sum(axis=1) < .45)
             & ~tonal & (crest >= 2.5) & (crest <= 10))
    result["tonal_ratio"] = round(float(tonal.mean()), 3)
    result["broadband_hits"] = int(broad.sum())
    # 排除长音、明显节拍器和只有几个孤立爆点夹在持续背景声中的片段。
    decay = power[np.minimum(hits+3, len(power)-1)] / power[hits]
    result["accepted"] = bool(broad.sum() >= max(5, .55 * len(hits))
                              and hits[broad][-1] - hits[broad][0] > 100
                              and np.median(decay) < .65
                              and floor < .45 * np.median(power[hits])
                              and peak <= 8 * np.median(heights)
                              and np.ptp(np.diff(hits)) > 1
                              and not _looped(frames))
    if result["accepted"]:
        # 有明显持续底声时，拒绝持续乐音和同时出现的多条稳定频带。
        sustained, simultaneous = sustained_tones(clip)
        result["sustained"] = round(sustained, 3)
        if floor >= .30*rms and (sustained >= .25 or simultaneous >= .05):
            result["accepted"] = False
    return result


def _starts(windows, blocked, length):
    """先扣掉禁区，包含剩余空档的首尾。不同型号的相邻窗口绝不拼接。"""
    stops = sorted((int(np.floor(a*RATE)), int(np.ceil(b*RATE))) for a, b in blocked if b > a)
    starts = set()
    for start, end in windows:
        left, right = max(0, int(np.ceil(start*RATE))), min(length, int(np.floor(end*RATE)))
        for a, b in [*stops, (right, right)]:
            if b <= left:
                continue
            last = min(right, a) - LENGTH
            if last >= left:
                starts.update(range(left, last+1, RATE//4))
                starts.add(last)
            left = max(left, b)
            if left + LENGTH > right:
                break
    return sorted(starts)


def select(samples, windows, blocked):
    """返回至多三段。允许单段交给同款跨视频合并，成品数量由调用方核验。"""
    # 按段数分层选最优互斥组合，避免一个居中的高分片段挤掉前后两段。
    starts = []
    best = [[(0, ())] * 4]
    for i in _starts(windows, blocked, len(samples)):
        m = metrics(samples[i:i+LENGTH])
        if not m["accepted"]:
            continue
        score = m["broadband_hits"] * 2 + m["hits"] - m["tonal_ratio"]
        prior = best[bisect_right(starts, i-LENGTH)]
        row = best[-1].copy()
        for k in range(1, 4):
            total, clips = prior[k-1]
            if len(clips) == k-1 and total + score > row[k][0]:
                row[k] = (total + score, clips + (i,))
        starts.append(i)
        best.append(row)
    chosen = max((clips for _, clips in best[-1]), key=len)
    return [(i/RATE, (i+LENGTH)/RATE) for i in chosen]


def save(path, samples, a, b):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        out.writeframes(samples[round(a*RATE):round(b*RATE)].tobytes())
