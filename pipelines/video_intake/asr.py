"""离线字幕与人声、背景乐时间线。所有外部模型都来自本地目录。"""
import hashlib
import math
from pathlib import Path
import re
import subprocess

from .schemas import Product, RawMeta, SubtitleMeta, VoiceInfo

SEACO_MODEL = "iic/speech_seaco_paraformer_large_asr_nat-zh-cn-16k-common-vocab8404-pytorch"
# ModelScope 仓库和各模型在权重、配置之外使用的本地资源。
CUDA_MODELS = {
    "seaco-paraformer": (SEACO_MODEL, ("am.mvn", "seg_dict", "tokens.json")),
    "fsmn-vad": ("iic/speech_fsmn_vad_zh-cn-16k-common-pytorch", ("am.mvn",)),
    "ct-punc": ("iic/punc_ct-transformer_cn-en-common-vocab471067-large",
                ("jieba_usr_dict", "tokens.json")),
}
RATE = 16000
Cue = tuple[float, float, str]  # 秒
_CLOCK = re.compile(r"([0-9]{2,}):([0-5][0-9]):([0-5][0-9]),([0-9]{3})")
_GLOSSARY = """机械键盘 轴体 热插拔 全键无冲 触发压力 触发行程 总行程 线性轴 段落轴 磁轴
定位板 轴下垫 卫星轴 平衡杆 消音棉 键帽 润轴 大键 触底 回弹 霍尔效应
Gasket PCB PBT ABS Cherry Switch Switches Stabilizer Linear Tactile HotSwap Rapid Trigger""".split()


def prepare_cuda_models(root: Path):
    """联网安装步骤，需要操作者单独执行。离线工作线程永远不调用。"""
    from modelscope.hub.snapshot_download import snapshot_download

    for name, (model_id, _) in CUDA_MODELS.items():
        snapshot_download(model_id, local_dir=str(root / "models" / name))


def build_hotwords(products: list[Product]) -> list[str]:
    terms = list(_GLOSSARY)
    for product in products:
        for name in product.brand_aliases + product.model_aliases:
            terms.extend([name, re.sub(r"\s+", "", name)])
    return list(dict.fromkeys(terms))


def _stamp(seconds):
    hours, ms = divmod(round(seconds * 1000), 3600000)
    minutes, ms = divmod(ms, 60000)
    seconds, ms = divmod(ms, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"


def _seconds(stamp):
    match = _CLOCK.fullmatch(stamp.strip())
    if not match:
        raise ValueError("SRT 时间格式错误")
    hours, minutes, seconds, ms = map(int, match.groups())
    return hours * 3600 + minutes * 60 + seconds + ms / 1000


def format_srt(cues: list[Cue]) -> str:
    return "\n".join(f"{i}\n{_stamp(a)} --> {_stamp(b)}\n{text.strip()}\n"
                     for i, (a, b, text) in enumerate(cues, 1))


def parse_srt(text: str) -> list[Cue]:
    """拒绝空行、缺序号、重叠和逆序，兼容 UTF-8 BOM 和 CRLF。"""
    text = text.removeprefix("\ufeff").strip().replace("\r\n", "\n")
    result = []
    for block in re.split(r"\n[ \t]*\n+", text):
        index, times, body = block.split("\n", 2)
        start, end = map(_seconds, times.split("-->"))
        if (not index.strip().isascii() or not index.strip().isdigit()
                or not body.strip() or "-->" in body or start >= end
                or (result and start < result[-1][1])):
            raise ValueError("SRT 字幕内容或顺序错误")
        result.append((start, end, body.strip()))
    return result


def read_cues(path: Path) -> list[Cue]:
    """无口播的试听原料没有时间线。已有时间线沿用阶段一的解析约束。"""
    return parse_srt(path.read_text("utf-8-sig")) if path.is_file() else []


def validate_srt(text: str, duration_sec: float | None = None) -> bool:
    if not isinstance(text, str):
        return False
    try:
        cues = parse_srt(text)
    except (ValueError, OverflowError):
        return False
    return duration_sec is None or cues[-1][1] <= duration_sec


def _merge(spans, duration):
    result = []
    for start, end in sorted(spans):
        start, end = max(0.0, float(start)), min(duration, float(end))
        if end <= start:
            continue
        if result and start <= result[-1][1]:
            result[-1][1] = max(end, result[-1][1])
        else:
            result.append([start, end])
    return result


def estimate_bgm(samples) -> list[list[float]]:
    """以 100ms 为窗，用连续能量、峰均比和过零率估计持续音。可能误判长音。"""
    size = RATE // 10
    spans = []
    start = None
    for i in range(0, len(samples) + 1, size):
        frame = list(samples[i:i + size:4])
        sustained = False
        if len(frame) == size // 4:
            energy = sum(x * x for x in frame) / len(frame)
            if energy > 1e-5 and max(map(abs, frame)) ** 2 < 14 * energy:
                crossings = sum((x >= 0) != (y >= 0) for x, y in zip(frame, frame[1:]))
                sustained = 12 <= crossings <= 160
        if sustained:
            if start is None:
                start = i
        elif start is not None:
            if i - start >= RATE:
                spans.append([start / RATE, i / RATE])
            start = None
    return spans


def bgm_covers_speech(speech, music):
    """两条时间线已排序并合并。所有疑似口播都必须完整落在背景音内。"""
    index = 0
    for start, end in speech:
        while index < len(music) and music[index][1] <= start:
            index += 1
        if index == len(music) or music[index][0] > start or music[index][1] < end:
            return False
    return bool(speech)


def _decode_pcm(path, *, stereo_average=False):
    from .download import resolve_ffmpeg

    # FFmpeg 浮点双声道默认按等功率合并，相关信号的峰值可能放大约 3 dB。
    # 只有切片分析显式要求算术平均，阶段一推理的输入保持原样。
    mono = ["-af", "pan=mono|c0=0.5*c0+0.5*c1"] if stereo_average else ["-ac", "1"]
    cmd = [resolve_ffmpeg(), "-nostdin", "-v", "error", "-xerror",
           "-protocol_whitelist", "file,pipe", "-i", str(path), "-map", "0:a:0",
           "-vn", *mono, "-ar", str(RATE), "-f", "f32le", "pipe:1"]
    data = subprocess.run(cmd, check=True, capture_output=True, timeout=600).stdout
    if not data:
        raise ValueError("空 PCM")
    return memoryview(data).cast("f")


class _FunASR:
    engine = "fsmn-vad"
    source = "asr_funasr"

    def __init__(self, models):
        self.models = models
        self.vad = self._load("fsmn-vad")
        self.asr = None

    def _load(self, name, **kwargs):
        from funasr import AutoModel

        path = self.models / name
        if not path.is_dir():
            raise FileNotFoundError(path)
        return AutoModel(model=str(path), device="cuda:0", disable_update=True,
                         local_files_only=True, check_latest=False, disable_pbar=True, **kwargs)

    def detect(self, samples):
        import numpy as np

        # 避免整条 45 分钟视频一次进入显存。
        chunk = RATE * 60
        for i in range(0, len(samples), chunk):
            array = np.frombuffer(samples[i:i + chunk], dtype="<f4").copy()
            result = self.vad.generate(input=array, max_single_segment_time=10000)
            for a, b in result[0]["value"]:
                yield i / RATE + a / 1000, i / RATE + b / 1000

    def recognize(self, samples, words):
        import numpy as np

        if self.asr is None:
            punc = self.models / "ct-punc"
            if not punc.is_dir():
                raise FileNotFoundError(punc)
            self.asr = self._load("seaco-paraformer", punc_model=str(punc))
        array = np.frombuffer(samples, dtype="<f4").copy()
        return self.asr.generate(input=array, hotword=" ".join(words))[0]["text"], ""


class _SenseVoice:
    engine = "silero-vad"
    source = "asr_sensevoice"

    def __init__(self, models):
        self.models = models
        self.asr = None

    def detect(self, samples):
        import numpy as np
        import sherpa_onnx

        silero = self.models / "silero_vad.onnx"
        if not silero.is_file():
            raise FileNotFoundError(silero)
        config = sherpa_onnx.VadModelConfig()
        config.silero_vad.model = str(silero)
        config.silero_vad.max_speech_duration = 10
        vad = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=30)
        # 新版绑定将每路输入状态拆到了独立 stream，旧版在 detector 上维护。
        stream = vad.create_stream() if hasattr(vad, "create_stream") else None
        for offset in range(0, len(samples) + RATE, RATE):
            chunk = np.frombuffer(samples[offset:offset + RATE], dtype="<f4")
            if stream is not None:
                if len(chunk):
                    stream.accept_waveform(RATE, chunk)
                else:
                    vad.flush(stream)
                while vad.is_ready(stream):
                    vad.process(stream)
                while not vad.empty(stream):
                    seg = vad.front_of(stream)
                    yield seg.start / RATE, (seg.start + len(seg.samples)) / RATE
                    vad.pop(stream)
            else:
                if len(chunk):
                    vad.accept_waveform(chunk)
                else:
                    vad.flush()
                while not vad.empty():
                    seg = vad.front
                    yield seg.start / RATE, (seg.start + len(seg.samples)) / RATE
                    vad.pop()

    def recognize(self, samples, words):
        import numpy as np
        import sherpa_onnx

        if self.asr is None:
            model = self.models / "sensevoice"
            for filename in ("model.int8.onnx", "tokens.txt"):
                if not (model / filename).is_file():
                    raise FileNotFoundError(model / filename)
            self.asr = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=str(model / "model.int8.onnx"), tokens=str(model / "tokens.txt"),
                num_threads=2, use_itn=True,
            )
        stream = self.asr.create_stream()
        stream.accept_waveform(RATE, np.frombuffer(samples, dtype="<f4"))
        self.asr.decode_stream(stream)
        return stream.result.text, getattr(stream.result, "event", "")


def _load_backend(models):
    try:
        import torch
    except ImportError:
        return _SenseVoice(models)
    return _FunASR(models) if torch.cuda.is_available() else _SenseVoice(models)


class Transcriber:
    def __init__(self, config, bgm_detector=estimate_bgm):
        self.models = config.root / "models"
        self.backend = None
        self.bgm_detector = bgm_detector

    def transcribe(self, meta: RawMeta, products: list[Product],
                   directory: Path) -> tuple[SubtitleMeta, VoiceInfo]:
        if self.backend is None:
            self.backend = _load_backend(self.models)
        duration = meta.duration_sec
        samples = _decode_pcm(directory / meta.audio.file)
        speech = _merge(self.backend.detect(samples), duration)
        speech_sec = math.fsum(b - a for a, b in speech)
        bgm = list(self.bgm_detector(samples))
        timeline = directory / "timeline.srt"
        native = directory / "native.srt"
        short_typing = meta.video_type == "typing" and round(speech_sec, 6) < 1.5
        cues = []
        if not short_typing:
            cc = ""
            if meta.platform == "bilibili" and native.is_file():
                try:
                    cc = native.read_text(encoding="utf-8-sig")
                except UnicodeDecodeError:
                    pass  # 非法 CC 回退识别
            if validate_srt(cc, duration):
                source, cues = "native_cc", parse_srt(cc)
            else:
                source = self.backend.source
                cues = self._recognize(samples, speech, build_hotwords(products), bgm, duration)
        music = _merge(bgm, duration)
        # FSMN 可能把持续纯音当作讲话。仅在成功识别却没有文本时使用背景音证据。
        if short_typing or (meta.video_type == "typing" and not cues and bgm_covers_speech(speech, music)):
            timeline.unlink(missing_ok=True)
            subtitle = SubtitleMeta("none")
        else:
            text = format_srt(cues)
            if not validate_srt(text, duration):
                raise ValueError("未生成有效时间线字幕")
            data = text.encode("utf-8")
            temp = timeline.with_suffix(".srt.tmp")
            temp.write_bytes(data)
            temp.replace(timeline)
            subtitle = SubtitleMeta(source, timeline.name, len(cues), hashlib.sha256(data).hexdigest())
        music_sec = math.fsum(b - a for a, b in music)
        voice = VoiceInfo(self.backend.engine, duration, min(1.0, speech_sec / duration),
                          min(1.0, music_sec / duration), speech, music)
        return subtitle, voice

    def _recognize(self, samples, speech, words, bgm, duration):
        cues = []
        max_ms = math.floor(duration * 1000)
        prev_b_ms = 0
        for start, end in speech:
            # 利用 VAD 给短句定时。限制连续讲话的单次输入长度。
            while start < end:
                stop = min(end, start + 12)
                a_ms = max(prev_b_ms, round(start * 1000))
                b_ms = min(max_ms, math.floor(stop * 1000))
                chunk = samples[round(start * RATE):round(stop * RATE)]
                if b_ms <= a_ms or len(chunk) == 0:
                    start = stop
                    continue
                text, event = self.backend.recognize(chunk, words)
                if re.search(r"<\|(?:BGM|Music)\|>", text, re.I) or re.search("bgm|music", event or "", re.I):
                    bgm.append([start, stop])
                text = re.sub(r"<\|[^|]*\|>", "", text).strip()
                if text:
                    cues.append((a_ms / 1000, b_ms / 1000, text))
                    prev_b_ms = b_ms
                start = stop
        return cues
