import asyncio
from contextlib import suppress
from typing import Iterator, Literal, Protocol

from backend.domain.ports import (
    InMemoryTicketStore,
    NoOpTelemetrySink,
    TelemetrySink,
    TicketStore,
)

from .zipformer import BLOCK, MAX_BYTES, Utterance, Zipformer


class Stream(Protocol):
    def start(self) -> None: ...
    def send(self, pcm: bytes) -> None: ...
    def finish(self) -> None: ...
    def events(self) -> Iterator[tuple[str, bool]]: ...
    def close(self) -> None: ...


class SpeechAdapter(Protocol):
    mode: Literal["local", "cloud"]
    model: str

    async def warmup(self) -> None: ...
    def open(self) -> Stream: ...


class Local:
    mode = "local"
    model = "Zipformer"

    def __init__(self, path):
        self.engine = Zipformer(path)

    async def warmup(self):
        await self.engine.warmup()

    def open(self):
        return LocalStream(self.engine)


class LocalStream:
    def __init__(self, model):
        from queue import SimpleQueue

        self.decoder = Utterance(model)
        self.queue = SimpleQueue()

    def start(self):
        pass

    def send(self, pcm):
        for event in self.decoder.accept(pcm, not pcm):
            self.queue.put((event["text"], event["final"]))

    def finish(self):
        self.send(b"")
        self.close()

    def events(self):
        yield from iter(self.queue.get, None)

    def close(self):
        self.queue.put(None)


class SpeechGateway:
    def __init__(
        self,
        provider: SpeechAdapter,
        traces=None,
        *,
        ticket_store: TicketStore | None = None,
        telemetry: TelemetrySink | None = None,
    ):
        self.provider = provider
        self.traces = traces
        self.ticket_store = (
            ticket_store if ticket_store is not None else InMemoryTicketStore()
        )
        self.telemetry = telemetry if telemetry is not None else NoOpTelemetrySink()
        self.slots = asyncio.Semaphore(3)

    async def warmup(self):
        await self.provider.warmup()

    def ticket(self):
        return {"ticket": self.ticket_store.issue(ttl_s=30, max_size=200)}

    async def stream(self, ws):
        await ws.accept()
        async with asyncio.timeout(200):
            auth = await asyncio.wait_for(ws.receive_json(), 5)
            ticket = auth.get("ticket") if isinstance(auth, dict) else None
            if (
                not isinstance(ticket, str)
                or not self.ticket_store.consume(ticket)
                or self.slots.locked()
            ):
                await ws.close(1008)
                return
            async with self.slots:
                trace = (
                    self.traces.begin(self.provider.mode, self.provider.model)
                    if self.traces
                    else None
                )
                engine = None
                status = "error"
                try:
                    engine = self.provider.open()
                    status = await self.duplex(ws, auth["requestId"], engine, trace)
                finally:
                    if trace:
                        trace.close(status)
                    if engine:
                        await asyncio.to_thread(engine.close)
                if ws.client_state.name == "CONNECTED":
                    await ws.close(1011 if status == "error" else 1000)

    async def _enqueue_frame(self, frames: asyncio.Queue, pcm: bytes | None) -> bool:
        # 单一生产者。水位高时等待引擎消化积压，结束标记也遵守同一上限。
        if frames.qsize() <= 0.8 * frames.maxsize:
            frames.put_nowait(pcm)
            return True
        with suppress(Exception):
            self.telemetry.inc_counter("keymind_audio_backpressure_total")
        try:
            await asyncio.wait_for(frames.put(pcm), timeout=0.5)
            return True
        except TimeoutError:
            # 不静默丢音后继续识别，避免残缺转写被当作完整指令。
            return False

    async def duplex(self, ws, request_id, engine, trace):
        # ready 后浏览器可能一次补发 40 帧，再留出实时帧和 finish 的位置。
        frames = asyncio.Queue(maxsize=64)
        started = asyncio.Event()
        finishing = False
        size = 0

        async def receive():
            # 独立监听取消，建连、发送和等待尾句时均可中断。
            received = 0
            while True:
                wait_seconds = 30 if started.is_set() else 25
                msg = await asyncio.wait_for(ws.receive(), wait_seconds)
                if msg["type"] == "websocket.disconnect":
                    return "error"
                if msg.get("text") == "cancel":
                    return "cancelled"
                if not started.is_set() or finishing:
                    raise ValueError("录音状态无效")
                if msg.get("text") == "finish":
                    pcm = None
                else:
                    pcm = msg.get("bytes")
                    if not pcm or len(pcm) % 2 or len(pcm) > BLOCK:
                        raise ValueError("音频帧无效")
                    received += len(pcm)
                    if received > MAX_BYTES:
                        raise ValueError("录音过长")
                    # 收到即留存，取消或上游故障时不丢尚未发给引擎的队尾。
                    if trace:
                        trace.audio(pcm)
                if not await self._enqueue_frame(frames, pcm):
                    return "error"

        async def send():
            nonlocal size, finishing
            await asyncio.to_thread(engine.start)
            started.set()
            await ws.send_json(
                {"type": "ready", "voiceTraceId": trace.id if trace else None}
            )
            while True:
                pcm = await frames.get()
                if pcm is None:
                    finishing = True
                    await asyncio.to_thread(engine.finish)
                    return
                size += len(pcm)
                await asyncio.to_thread(engine.send, pcm)

        async def publish():
            await started.wait()
            events = engine.events()
            start = segment = revision = 0
            while True:
                item = await asyncio.to_thread(next, events, None)
                if item is None:
                    if not finishing:
                        raise RuntimeError("提前结束")
                    return
                text, final = item
                revision += 1
                event = dict(
                    type="final" if final else "partial",
                    utteranceId=request_id,
                    segmentId=segment,
                    revision=revision,
                    text=text,
                    isFinal=final,
                    audioSpan=[start, size // 32],
                )
                if trace:
                    trace.asr(event)
                await ws.send_json(event)
                if final:
                    start = size // 32
                    segment += 1

        async def exchange():
            async with asyncio.TaskGroup() as group:
                group.create_task(send())
                group.create_task(publish())

        reader = asyncio.create_task(receive())
        upstream = asyncio.create_task(exchange())
        try:
            done, _ = await asyncio.wait(
                [reader, upstream], return_when=asyncio.FIRST_COMPLETED
            )
            if reader in done:
                return reader.result()
            await upstream
            await ws.send_json({"type": "finished"})
            return "completed"
        finally:
            reader.cancel()
            upstream.cancel()
            await asyncio.gather(reader, upstream, return_exceptions=True)
