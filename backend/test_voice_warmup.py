"""语音启动与首轮回放。云端只接替身，向量缓存只写临时目录。"""

import asyncio
import json
import logging
import os
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import httpx

from backend.domain.catalog import SearchCriteria
from backend.infrastructure import dashscope_asr as asr
from backend.infrastructure import semantic_preview as semantic
from backend.infrastructure.knowledge import Knowledge
from backend.infrastructure.retrieval import Embeddings
from backend.infrastructure.speech import Local, SpeechGateway
from backend.infrastructure.zipformer import BLOCK, Zipformer
from backend.presentation.api import create


class StartupTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, KEYMIND_STARTUP_WARMUP="1"))

    def app(self, provider, knowledge, preview):
        return create(
            SimpleNamespace(by_id={}), None, SpeechGateway(provider), None, None,
            Path(__file__), semantic_preview=preview, knowledge=knowledge,
        )

    async def test_lifespan_isolates_failures_and_cancels_before_close(self):
        running = asyncio.Event()
        stopped = asyncio.Event()

        async def slow():
            running.set()
            try:
                await asyncio.Future()
            finally:
                stopped.set()

        speech = AsyncMock()
        speech.warmup.side_effect = RuntimeError("https://secret.invalid/ 转写")
        knowledge = AsyncMock()
        preview = AsyncMock()
        preview.warmup.side_effect = slow
        preview.aclose.side_effect = lambda: self.assertTrue(stopped.is_set())
        app = self.app(speech, knowledge, preview)
        with self.assertLogs("backend.infrastructure.warmup", "WARNING") as logs:
            async with asyncio.timeout(2):
                async with app.router.lifespan_context(app):
                    await running.wait()
                    self.assertFalse(stopped.is_set())
        speech.warmup.assert_awaited_once()
        knowledge.warmup.assert_awaited_once()
        preview.aclose.assert_awaited_once()
        self.assertIn("RuntimeError", logs.output[0])
        self.assertNotIn("secret", str(logs.output))
        self.assertNotIn("转写", str(logs.output))

    async def test_global_opt_out_preserves_normal_shutdown(self):
        os.environ["KEYMIND_STARTUP_WARMUP"] = "0"
        services = [AsyncMock() for _ in range(3)]
        app = self.app(*services)
        async with app.router.lifespan_context(app):
            await asyncio.sleep(0)
        for service in services:
            service.warmup.assert_not_called()
        services[-1].aclose.assert_awaited_once()

    async def test_shutdown_does_not_wait_for_sdk_or_expose_late_logs(self):
        os.environ.pop("KEYMIND_STARTUP_WARMUP")
        started, resume, closed = (threading.Event() for _ in range(3))
        log = logging.getLogger("httpx")

        def lookup(prefix):
            started.set()
            resume.wait(3)
            log.warning("https://secret.invalid/")
            return SimpleNamespace(vocabularies=[
                dict(target_model=asr.QWEN_STREAMING, status="OK", vocabulary_id="v")
            ])

        provider = asr.DashScope(asr.QWEN_STREAMING, "offline")
        app = self.app(provider, None, None)
        with patch.object(asr, "Client") as make, self.assertLogs("httpx") as logs:
            make.return_value.audio.vocabularies.list.side_effect = lookup
            make.return_value.close.side_effect = closed.set
            try:
                async with asyncio.timeout(2):
                    async with app.router.lifespan_context(app):
                        self.assertTrue(await asyncio.to_thread(started.wait, 1))
                        log.info("正常请求")
            finally:
                resume.set()
            self.assertTrue(await asyncio.to_thread(closed.wait, 1))
            self.assertEqual([r.getMessage() for r in logs.records], ["正常请求"])


class SpeechTests(unittest.IsolatedAsyncioTestCase):
    async def test_silent_final_block_uses_an_isolated_decoder(self):
        with patch.object(Zipformer, "__init__", return_value=None):
            local = Local("offline")
        with patch("backend.infrastructure.zipformer.OnlineDecoder") as decoder:
            decoder.return_value.accept.return_value = ""
            await local.warmup()
            decoder.assert_called_once_with(local.engine)
            decoder.return_value.accept.assert_called_once_with(bytes(BLOCK), True)
        self.assertEqual(local.open().decoder.size, 0)

    async def test_table_lookup_is_outside_the_first_stream(self):
        for model, prefix in asr.PREFIXES.items():
            with self.subTest(model=model), patch.object(asr, "Client") as make:
                temporary, live = Mock(), Mock()
                make.side_effect = [temporary, live]
                tables = temporary.audio.vocabularies
                tables.list.return_value.vocabularies = [
                    dict(target_model=model, status="OK", vocabulary_id="cached")
                ]
                provider = asr.DashScope(model, "offline")
                await provider.warmup()
                await provider.warmup()
                tables.list.assert_called_once_with(prefix=prefix)
                temporary.close.assert_called_once()
                stream = provider.open()
                try:
                    stream.start()
                    live.audio.vocabularies.list.assert_not_called()
                    self.assertEqual(
                        live.audio.asr.recognize.call_args.kwargs["vocabulary_id"],
                        "cached",
                    )
                finally:
                    stream.close()
                live.close.assert_called_once()

    async def test_no_client_for_inline_or_explicit_vocabulary(self):
        with patch.object(asr, "Client") as make:
            await asr.DashScope(asr.QWEN, "offline").warmup()
            await asr.DashScope(asr.QWEN_STREAMING, "offline", "fixed").warmup()
            make.assert_not_called()

    async def test_failed_table_lookup_closes_client_and_allows_retry(self):
        provider = asr.DashScope(asr.QWEN_STREAMING, "offline")
        with patch.object(asr, "Client") as make:
            tables = make.return_value.audio.vocabularies
            tables.list.side_effect = OSError("offline")
            with self.assertRaises(OSError):
                await provider.warmup()
            make.return_value.close.assert_called_once()
            tables.list.side_effect = None
            tables.list.return_value.vocabularies = []
            tables.create.return_value.vocabulary_id = "created"
            await provider.warmup()
            self.assertEqual(provider._vocabulary, "created")

    async def test_buffered_burst_and_finish_survive_a_slow_sender(self):
        ready = asyncio.Event()
        drained = threading.Event()
        finished = threading.Event()
        frames = [i.to_bytes(2, "little") for i in range(40)]
        messages = iter([{"bytes": pcm} for pcm in frames] + [{"text": "finish"}])

        async def receive():
            await ready.wait()
            msg = next(messages, None)
            if msg is None:
                drained.set()
                await asyncio.Future()
            return {"type": "websocket.receive", **msg}

        def events():
            finished.wait(2)
            yield from ()

        ws = AsyncMock()
        ws.receive.side_effect = receive
        ws.send_json.side_effect = lambda _: ready.set()
        engine = Mock()
        engine.send.side_effect = lambda _: drained.wait(2)
        engine.events.side_effect = events
        engine.finish.side_effect = finished.set
        try:
            async with asyncio.timeout(4):
                result = await SpeechGateway(None).duplex(ws, "id", engine, None)
        finally:
            drained.set()
            finished.set()
        self.assertEqual(result, "completed")
        self.assertEqual([call.args[0] for call in engine.send.call_args_list], frames)


class KnowledgeTests(unittest.IsolatedAsyncioTestCase):
    async def test_embedding_pool_is_created_off_loop_and_reused(self):
        threads = []
        create_client = httpx.AsyncClient

        def factory(**options):
            threads.append(threading.get_ident())
            return create_client(**options)

        def reply(request):
            rows = json.loads(request.content)["input"]
            return httpx.Response(200, json={"data": [
                dict(index=i, embedding=[1.0, 0.0]) for i in range(len(rows))
            ]})

        provider = Embeddings(
            "https://example.invalid", "text-embedding-v4", "offline",
            httpx.MockTransport(reply),
        )
        self.addAsyncCleanup(provider.aclose)
        with patch("httpx.AsyncClient", side_effect=factory):
            await asyncio.gather(provider.encode(["甲"] * 11), provider.encode(["乙"]))
        self.assertEqual(len(threads), 1)
        self.assertNotEqual(threads[0], threading.get_ident())

    async def test_failed_embedding_batch_drains_peers_before_return(self):
        waiting, cancelled = asyncio.Event(), asyncio.Event()

        async def reply(request):
            if len(json.loads(request.content)["input"]) == 10:
                await waiting.wait()
                return httpx.Response(503)
            waiting.set()
            try:
                await asyncio.Future()
            finally:
                cancelled.set()

        provider = Embeddings(
            "https://example.invalid", "text-embedding-v4", "offline",
            httpx.MockTransport(reply),
        )
        card = dict(title="轴体", keywords=["轴体"], summary="轴体", category="轴体",
                    sourceId="test", passageId="item", status="published", revoked=False)
        kb = Knowledge([card] * 11, provider)
        self.addAsyncCleanup(kb.aclose)
        async with asyncio.timeout(2):
            with self.assertRaises((httpx.HTTPStatusError, ExceptionGroup)):
                await kb.warmup()
        self.assertTrue(cancelled.is_set())
        self.assertIsNone(kb.index)

    async def test_prebuild_reuses_cache_and_rechecks_eligibility(self):
        cards = [
            dict(title=label, keywords=[label], summary=label, category=label,
                 sourceId=label, passageId=label, status="published", revoked=False)
            for label in ("键盘", "轴体")
        ]
        embeddings = Embeddings(
            "https://example.invalid", "mock", "offline",
            httpx.MockTransport(lambda _: httpx.Response(503)),
        )
        embeddings.encode = AsyncMock(side_effect=lambda texts: [[1., 0.] for _ in texts])
        with tempfile.TemporaryDirectory() as cache:
            seed = Knowledge(cards, embeddings, cache_dir=cache)
            await seed.warmup()
            embeddings.encode.assert_awaited_once_with(seed.docs)
            await seed.aclose()
            embeddings.encode.reset_mock()
            kb = Knowledge(cards, embeddings, cache_dir=cache)
            self.addAsyncCleanup(kb.aclose)
            await asyncio.gather(kb.warmup(), kb.warmup())
            embeddings.encode.assert_not_called()
            self.assertIsNotNone(embeddings._pool._client)
            before = kb.index
            self.assertEqual(before[0], (0, 1))
            self.assertEqual(before[1].count("cards").count, 2)
            await kb.retrieve("轴体", "键盘", cross_category=True)
            self.assertIs(kb.index, before)
            embeddings.encode.assert_awaited_once_with(["轴体"])
            cards[0]["revoked"] = True
            await kb.retrieve("轴体", "键盘", cross_category=True)
            self.assertEqual(kb.index[0], (1,))

    async def test_empty_or_unconfigured_knowledge_skips_embedding(self):
        for provider in (None, AsyncMock()):
            kb = Knowledge([], provider)
            await kb.warmup()
            self.assertIsNone(kb.index)
            if provider:
                provider.encode.assert_not_called()


class SemanticTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(
            os.environ, KEYMIND_MODEL="offline", KEYMIND_API_KEY="private",
            KEYMIND_SEMANTIC_PREVIEW="1", KEYMIND_MODEL_URL="https://example.invalid",
        ))
        os.environ.pop("KEYMIND_LLM_WARMUP", None)
        self.requests = []

        def reply(request):
            self.requests.append(request)
            return httpx.Response(200, content=b"data: [DONE]\n\n")

        self.service = semantic.SemanticPreviewer(transport=httpx.MockTransport(reply))
        self.addAsyncCleanup(self.service.aclose)

    async def test_default_one_token_shares_prefix_and_pool(self):
        await self.service.warmup()
        client = self.service._client
        self.assertEqual(len(self.requests), 1)
        request = self.requests[0]
        self.assertEqual(request.url.path, "/chat/completions")
        self.assertLessEqual(request.extensions["timeout"]["read"], 5)
        warm = json.loads(request.content)
        self.assertEqual(warm["max_tokens"], 1)
        self.assertEqual(warm["messages"][0]["role"], "system")
        async for _ in self.service.stream_preview("适合宿舍", SearchCriteria(), "keyboard"):
            pass
        self.assertIs(client, self.service._client)
        live = json.loads(self.requests[1].content)
        self.assertEqual(warm["messages"][0], live["messages"][0])
        self.assertNotIn("max_tokens", live)

    async def test_request_opt_out_still_prepares_pool(self):
        os.environ["KEYMIND_LLM_WARMUP"] = "0"
        await self.service.warmup()
        self.assertFalse(self.service._client.is_closed)
        self.assertEqual(self.requests, [])

    async def test_disabled_does_not_create_pool(self):
        self.service.enabled = False
        await self.service.warmup()
        self.assertIsNone(self.service._client)
        self.assertEqual(self.requests, [])

    async def test_network_failure_logs_no_request_details(self):
        def fail(request):
            raise httpx.ConnectError("private https://example.invalid/ 转写")

        self.service.transport = httpx.MockTransport(fail)
        with self.assertLogs(semantic.__name__, "WARNING") as logs:
            await self.service.warmup()
        self.assertIn("ConnectError", logs.output[0])
        for secret in ("private", "example.invalid", "转写"):
            self.assertNotIn(secret, str(logs.output))

    async def test_http_failure_suppresses_transport_url(self):
        self.service.transport = httpx.MockTransport(lambda _: httpx.Response(503))
        with self.assertLogs(level="INFO") as logs:
            await self.service.warmup()
        self.assertIn("HTTPStatusError", str(logs.output))
        self.assertNotIn("example.invalid", str(logs.output))
