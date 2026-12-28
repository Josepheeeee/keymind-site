"""python -m backend.bench_voice_coldstart

离线测首轮等待时间。每轮新建服务，预热在计时区间外完成。
仅模拟麦克风、票据及云端等待，使用生产 ASR、语义预览和向量索引代码。
不加载应用、.env、语音记录或真实向量缓存。
"""

import asyncio
import json
import os
import tempfile
import time
from contextlib import aclosing
from pathlib import Path
from statistics import median
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from backend.domain.catalog import SearchCriteria
from backend.infrastructure import dashscope_asr as asr
from backend.infrastructure.knowledge import Knowledge
from backend.infrastructure.semantic_preview import SemanticPreviewer
from backend.infrastructure.zipformer import BLOCK, Utterance, Zipformer

RUNS = 5
MIC, TICKET, VOCAB, SOCKET = 120, 35, 100, 65
COLD_PREFIX, TOKEN = 100, 20


def elapsed(start):
    return (time.perf_counter() - start) * 1000


async def delay(ms):
    # Windows 低分辨率事件循环的 asyncio.sleep 可能提前唤醒。
    await asyncio.to_thread(time.sleep, ms / 1000)


async def connect(warm):
    provider = asr.DashScope(asr.QWEN_STREAMING, "offline")

    def lookup(prefix):
        time.sleep(VOCAB / 1000)
        row = dict(target_model=provider.model, status="OK", vocabulary_id="offline")
        return SimpleNamespace(vocabularies=[row])

    with patch.object(asr, "Client") as client:
        audio = client.return_value.audio
        audio.vocabularies.list.side_effect = lookup
        session = audio.asr.recognize.return_value
        session.start.side_effect = lambda: time.sleep(SOCKET / 1000)
        if warm:
            await provider.warmup()
            audio.vocabularies.list.reset_mock()

        async def handshake():
            await delay(TICKET)
            if not warm:
                await delay(MIC)
            stream = provider.open()
            await asyncio.to_thread(stream.start)
            return stream

        start = time.perf_counter()
        if warm:
            stream, _ = await asyncio.gather(handshake(), delay(MIC))
        else:
            stream = await handshake()
        ms = elapsed(start)
        stream.close()
        if audio.vocabularies.list.call_count != int(not warm):
            raise RuntimeError("开麦时的热词表查询次数不符")
        if audio.asr.recognize.call_args.kwargs.get("vocabulary_id") != "offline":
            raise RuntimeError("未使用热词表")
        return ms


async def semantic(warm):
    prefixes = set()
    calls = []
    phrase = "听一下第一个键盘的声音"
    command = json.dumps({"cmd": "play", "target": "第1款", "w": phrase}) + "\n"
    packet = json.dumps({"choices": [{"delta": {"content": command}}]})

    async def reply(request):
        body = json.loads(request.content)
        calls.append(body.get("max_tokens"))
        prefix = body["messages"][0]["content"]
        if prefix not in prefixes:
            await delay(COLD_PREFIX)
            prefixes.add(prefix)
        await delay(TOKEN)
        if body.get("max_tokens") == 1:
            return httpx.Response(200, json={"choices": [{"message": {"content": "1"}}]})
        return httpx.Response(200, content=f"data: {packet}\n\ndata: [DONE]\n\n")

    async with aclosing(SemanticPreviewer(transport=httpx.MockTransport(reply))) as service:
        if warm:
            await service.warmup()
        start = time.perf_counter()
        async for frame in service.stream_preview(phrase, SearchCriteria(), "keyboard"):
            pass
        ms = elapsed(start)
        if calls != ([1, None] if warm else [None]):
            raise RuntimeError("语义预览请求次数或输出上限不符")
        if not frame.voiceCommand or len(prefixes) != 1:
            raise RuntimeError("语义预览未使用同一系统前缀完成指令")
        return ms


class OfflineVectors:
    url = model = "offline"

    async def encode(self, texts):
        return [[1.0] * 256 for _ in texts]

    async def aclose(self):
        pass


async def retrieval(warm, cache):
    cards = [
        dict(
            title=f"轴体{i}", summary="轴体", keywords=["轴体"], category="switch",
            status="published", revoked=False, sourceId=f"bench{i}", passageId="1",
        )
        for i in range(64)
    ]
    async with aclosing(Knowledge(cards, OfflineVectors(), cache_dir=cache)) as service:
        if warm:
            await service.warmup()
            if not service.index:
                raise RuntimeError("向量索引未预热")
        start = time.perf_counter()
        results = await service.retrieve("轴体", "switch", cross_category=True)
        ms = elapsed(start)
        if not results or not service.index:
            raise RuntimeError("未命中向量检索路径")
        return ms


def first_window(model):
    # 100 ms 首块只够初始化解码器。继续送到第一个完整编码窗口，避免漏测 encoder。
    window_bytes = (400 + (model.window - 1) * 160 - 120) * 2
    pcm = bytes(BLOCK)
    start = time.perf_counter()
    utterance = Utterance(model)
    utterance.accept(pcm)
    first = elapsed(start)
    for _ in range(BLOCK, window_bytes, BLOCK):
        utterance.accept(pcm)
    return first, elapsed(start)


async def local(path, warm):
    model = Zipformer(path)
    if warm:
        await model.warmup()
    # 和 SpeechGateway 一样在线程池内推理，仅计计算耗时，不计排队与模型构造。
    return await asyncio.to_thread(first_window, model)


async def main():
    default = (
        Path.home() / "AppData/Local/KeyMind/models"
        / "sherpa-onnx-streaming-zipformer-zh-14M-2023-02-23"
    )
    path = Path(os.getenv("KEYMIND_ASR") or default)
    has_model = (path / "tokens.txt").is_file()
    samples = {False: [], True: []}
    with tempfile.TemporaryDirectory() as cache, patch.dict(
        os.environ,
        KEYMIND_MODEL="offline",
        KEYMIND_API_KEY="offline",
        KEYMIND_MODEL_URL="https://offline.invalid",
        KEYMIND_SEMANTIC_PREVIEW="1",
        KEYMIND_LLM_WARMUP="1",
        KEYMIND_SNAPSHOT_DIR="",
    ):
        await retrieval(False, cache)  # 两组从同一份合成磁盘缓存开始。
        for run in range(RUNS):
            for warm in ((False, True) if run % 2 == 0 else (True, False)):
                row = [
                    await connect(warm),
                    await semantic(warm),
                    await retrieval(warm, cache),
                ]
                if has_model:
                    row.extend(await local(path, warm))
                samples[warm].append(row)

    print(f"Offline median of {RUNS} runs (ms), serial/cold vs parallel/pre-warmed")
    print(
        f"Simulated ms: mic={MIC}, ticket={TICKET}, vocab={VOCAB}, WS={SOCKET}, "
        f"TLS+prefix={COLD_PREFIX}, token={TOKEN}"
    )
    labels = ["Mic + ASR ready (sim)", "LLM first reply (sim)", "Qdrant 64x256 (local)"]
    if has_model:
        labels.extend(["Zipformer first 100ms (local)", "Zipformer first window (local)"])
    else:
        print("Zipformer unavailable; set KEYMIND_ASR to the local model directory.")
    print(f"{'Stage':<32} {'Before':>9} {'After':>9} {'Saved':>9}")
    for i, name in enumerate(labels):
        a, b = (median(row[i] for row in group) for group in samples.values())
        print(f"{name:<32} {a:9.2f} {b:9.2f} {1 - b / a:9.1%}")


if __name__ == "__main__":
    asyncio.run(main())
