import asyncio
import threading
from contextlib import closing

from dashscope import Client

from .warmup import quiet_warmup_logs

QWEN = "qwen3-asr-flash-realtime"
QWEN_STREAMING = "qwen-audio-3.1-asr-flash-streaming"
MODELS = (QWEN, QWEN_STREAMING, "fun-asr-realtime", "paraformer-realtime-v2")
PREFIXES = {
    QWEN_STREAMING: "kmq31v1",
    "fun-asr-realtime": "kmfunv1",
    "paraformer-realtime-v2": "kmparav1",
}
WORDS = "无线 数字区 静音轴 配列 TKL PBT ABS dBA 机械键盘 热插拔".split()
WS = "wss://dashscope.aliyuncs.com/api-ws/v1/"


class DashScope:
    mode = "cloud"

    def __init__(self, model, key, vocabulary=None):
        if model not in MODELS or not key:
            raise ValueError("百炼配置无效")
        self.model = model
        self._key = key
        self._vocabulary = vocabulary
        self._lock = threading.Lock()

    def vocabulary(self, client):
        with self._lock:
            if not self._vocabulary:
                prefix = PREFIXES[self.model]
                tables = client.audio.vocabularies
                for row in tables.list(prefix=prefix).vocabularies:
                    if (
                        row.get("target_model") == self.model
                        and row.get("status") == "OK"
                    ):
                        self._vocabulary = row["vocabulary_id"]
                        break
                else:
                    self._vocabulary = tables.create(
                        target_model=self.model,
                        prefix=prefix,
                        vocabulary=[{"text": word, "weight": 4} for word in WORDS],
                    ).vocabulary_id
                if not self._vocabulary:
                    raise RuntimeError("热词表不可用")
            return self._vocabulary

    def _client(self, timeout):
        return Client(api_key=self._key, region="cn-beijing", timeout=timeout, max_retries=0)

    async def warmup(self):
        if self._vocabulary or self.model not in PREFIXES:
            return

        def resolve():
            # 持有客户端的线程负责关闭，即使等待它的协程已被取消。
            with quiet_warmup_logs(), closing(self._client(timeout=4)) as client:
                self.vocabulary(client)

        await asyncio.to_thread(resolve)

    def open(self):
        return CloudStream(self, self._client(timeout=10))


class CloudStream:
    def __init__(self, provider, client):
        self.provider = provider
        self.client = client
        self.qwen = provider.model == QWEN
        self.session = None
        self.closed = threading.Event()

    def start(self):
        options = dict(model=self.provider.model, timeout=12)
        audio = self.client.audio
        if self.qwen:
            self.session = audio.realtime.connect(ws_url=WS + "realtime", **options)
        else:
            vocab_id = None
            try:
                vocab_id = self.provider.vocabulary(self.client)
            except Exception:
                vocab_id = None
            recognize_kwargs = dict(
                format="pcm",
                sample_rate=16000,
                ws_url=WS + "inference",
                **options,
            )
            if self.provider.model == QWEN_STREAMING:
                # 加快短条件定稿。只改变句子边界，不提前结束整轮录音。
                recognize_kwargs["parameters"] = {"max_sentence_silence": 300}
            if vocab_id:
                recognize_kwargs["vocabulary_id"] = vocab_id
            self.session = audio.asr.recognize(**recognize_kwargs)
        try:
            if self.closed.is_set():
                return
            if self.qwen:
                self.session.connect()
                self.session.send_event(
                    {
                        "type": "session.update",
                        "session": {
                            "input_audio_format": "pcm",
                            "sample_rate": 16000,
                            "input_audio_transcription": {
                                "language": "zh",
                                "corpus": {
                                    "text": "机械键盘选购术语：" + "、".join(WORDS)
                                },
                            },
                            "turn_detection": {
                                "type": "server_vad",
                                "threshold": 0.0,
                                "silence_duration_ms": 400,
                            },
                        },
                    }
                )
            else:
                self.session.start()
        finally:
            if self.closed.is_set():
                self.session.close()

    def send(self, pcm):
        if self.qwen:
            self.session.append_audio(pcm)
        else:
            self.session.send_audio_frame(pcm)

    def finish(self):
        if self.qwen:
            self.session.end_session()
        else:
            self.session.stop()

    def events(self):
        for event in self.session.events():
            kind = event.get("type") or event.get("header", {}).get("event", "")
            if kind in ("session.finished", "task-finished"):
                return
            if kind in ("error", "task-failed") or kind.endswith(".failed"):
                raise RuntimeError("百炼识别失败")
            if kind == "conversation.item.input_audio_transcription.text":
                yield (event.get("text") or "") + (event.get("stash") or ""), False
            elif kind == "conversation.item.input_audio_transcription.completed":
                yield event.get("transcript") or "", True
            elif kind == "result-generated":
                sentence = (
                    event.get("payload", {}).get("output", {}).get("sentence") or {}
                )
                if not sentence.get("heartbeat") and sentence.get("text"):
                    yield (
                        sentence["text"],
                        bool(
                            sentence.get("sentence_end")
                            or sentence.get("end_time") is not None
                        ),
                    )
        raise RuntimeError("百炼连接提前结束")

    def close(self):
        self.closed.set()
        try:
            if self.session is not None:
                self.session.close()
        finally:
            self.client.close()
