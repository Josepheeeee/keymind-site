"""走真实 httpx 异步读取和调度路径。所有 HTTP 数据均来自进程内 MockTransport。"""

import asyncio
import json
import os
import secrets
import unittest
from unittest.mock import patch

import httpx

from docs.experiments.E19.parsers import LiveClient, SemanticParser, aligned
from docs.experiments.E19.scheduler import SkydiveSemanticScheduler
from docs.experiments.E19.schema import SCHEMA_REGISTRY


def frame(text, rev=1, final=True):
    return {"segmentId": 0, "revision": rev, "text": text, "isFinal": final, "timestampMs": rev}


def sse(data):
    return ("data: " + json.dumps(data, ensure_ascii=False) + "\r\n\r\n").encode()


def delta(text):
    return sse({"choices": [{"delta": {"content": text}}]})


DONE = b"data: [DONE]\r\n\r\n"
PRICE = '{"f":"maxYuan","v":499.5,"w":"499.5元","s":"e"}\n'
QUIET = '{"f":"quiet","v":true,"w":"别吵","s":"i"}\n'
KNOB = '{"f":"knob","v":true,"w":"旋钮","s":"e"}\n'


class ByteStream(httpx.AsyncByteStream):
    """连接能否被及时释放，由底层响应流观察。"""

    def __init__(self, chunks):
        self.chunks = chunks
        self.closed = asyncio.Event()

    async def __aiter__(self):
        async for chunk in self.chunks:
            yield chunk

    async def aclose(self):
        self.closed.set()
        await self.chunks.aclose()


class LiveStreamTests(unittest.IsolatedAsyncioTestCase):
    def make(self, *streams, group="pure_llm", stream=True, **timeouts):
        self.requests = []
        self.published = []
        self.streams = [ByteStream(source) for source in streams]

        def respond(request):
            self.requests.append(json.loads(request.content))
            if not stream:
                return httpx.Response(
                    200, json={"choices": [{"message": {"content": PRICE + QUIET}}]}
                )
            return httpx.Response(
                200,
                stream=self.streams[len(self.requests) - 1],
                headers={"Content-Type": "text/event-stream; charset=utf-8"},
            )

        with patch.dict(os.environ, {"E19_HTTP_TEST": secrets.token_hex()}):
            client = LiveClient(
                "deepseek",
                api_key_env="E19_HTTP_TEST",
                transport=httpx.MockTransport(respond),
                **timeouts,
            )
        self.addAsyncCleanup(client.aclose)
        parser = SemanticParser(SCHEMA_REGISTRY["keyboard"], group, client, stream=stream)

        def record(job, result, stage, elapsed):
            self.published.append((job.revision, stage, result.criteria.copy()))

        return SkydiveSemanticScheduler(parser, debounce_ms=0, on_result=record)

    async def test_no_same_revision_bounce_from_rules_or_semantic_lines(self):
        async def chunks():
            for row in (
                '{"f":"maxYuan","v":500,"w":"500以内","s":"e"}',
                '{"f":"wireless","v":"must","w":"必须无线","s":"e"}',
                '{"f":"maxYuan","v":450,"w":"450","s":"e"}',
                '{"f":"wireless","v":null,"w":"取消无线","s":"e"}',
                '{"f":"knob","v":false,"w":"不要旋钮","s":"e"}',
                '{"f":"knob","v":true,"w":"要个旋钮","s":"e"}',
            ):
                yield delta(row + "\n")
            yield DONE

        scheduler = self.make(chunks(), group="hybrid")
        await scheduler.submit(frame("500以内必须无线，不对改到450取消无线，要个旋钮又不要旋钮"))
        result = await scheduler.drain()
        self.assertIs(result.criteria["knob"], False)
        for _, _, patch in self.published:
            self.assertEqual(patch["maxFen"], 45000)
            self.assertIsNone(patch["wireless"])
            self.assertIsNot(patch.get("knob"), True)

    async def test_explicit_clear_requires_strictly_later_evidence(self):
        async def chunks(later):
            yield delta('{"f":"wireless","v":"wired_only","w":"取消无线","s":"e"}\n')
            if later:
                yield delta('{"f":"wireless","v":"wired_only","w":"' + later + '","s":"e"}\n')
            yield DONE

        for later in ("", "纯有线", "只接线"):
            scheduler = self.make(chunks(later), group="hybrid")
            await scheduler.submit(frame("必须无线，取消无线" + ("，改成" + later if later else "")))
            result = await scheduler.drain()
            self.assertEqual(result.criteria, {"wireless": "wired_only" if later else None})
            self.assertEqual(result.highlights[0]["spanText"], later or "取消无线")
            if not later:
                self.assertTrue(all(p["wireless"] is None for _, _, p in self.published))

    async def test_semantic_budget_rejection_and_later_explicit_bound(self):
        async def chunks():
            yield delta('{"f":"maxYuan","v":370,"w":"370","s":"e"}\n')
            yield delta('{"a":"请说明明确的预算区间。"}\n')
            yield delta('{"f":"maxYuan","v":668,"w":"668以内","s":"e"}\n')
            yield delta('{"a":"请确认预算上限"}\n')
            yield DONE

        scheduler = self.make(chunks())
        await scheduler.submit(frame("大概370块，改成668以内"))
        result = await scheduler.drain()
        self.assertTrue(all(p.get("maxFen") != 37000 for _, _, p in self.published))
        self.assertEqual(result.criteria, {"maxFen": 66800})
        self.assertFalse(result.ambiguities)

    async def test_sse_utf8_ndjson_split_early_publish_and_usage(self):
        paused, release = asyncio.Event(), asyncio.Event()

        async def chunks():
            # 网络分块切开多字节中文，SSE 的两个 delta 又切开了同一条 NDJSON。
            packet = b": heartbeat\r\n\r\n" + delta(PRICE[:15]) + delta(PRICE[15:] + QUIET[:9])
            for byte in packet:
                yield bytes([byte])
            paused.set()
            await release.wait()
            yield delta(QUIET[9:].rstrip())
            yield sse({"choices": [], "usage": {"prompt_tokens": 101, "completion_tokens": 27}})
            yield DONE
            self.fail("收到 [DONE] 后仍在读取")

        scheduler = self.make(chunks())
        await scheduler.submit(frame("🎧499.5元，办公室别吵"))
        await asyncio.wait_for(paused.wait(), 1)
        self.assertEqual(self.published, [(1, "semantic_stream", {"maxFen": 49950})])
        self.assertIsNotNone(scheduler.telemetry["firstSemanticMs"])
        self.assertIsNone(scheduler.telemetry["finalToResultMs"])
        release.set()
        result = await asyncio.wait_for(scheduler.drain(), 1)
        self.assertTrue(self.requests[0]["stream"])
        self.assertTrue(self.requests[0]["stream_options"]["include_usage"])
        self.assertNotIn("response_format", self.requests[0])
        self.assertEqual(result.criteria, {"maxFen": 49950, "quiet": True})
        self.assertTrue(all(aligned(scheduler.transcript, m) for m in result.highlights))
        self.assertEqual(scheduler.telemetry["totalTokens"], 128)
        self.assertEqual(self.published[-1][1], "semantic")
        self.assertTrue(self.streams[0].closed.is_set())

    async def test_fences_malformed_line_and_missing_usage(self):
        async def chunks():
            yield delta("```json\n" + PRICE + '{"f":\n' + QUIET)
            yield delta('{"a":"请确认预算"}\n```\n')
            yield DONE

        scheduler = self.make(chunks())
        await scheduler.submit(frame("499.5元，别吵"))
        result = await scheduler.drain()
        self.assertEqual(result.criteria, {"maxFen": 49950, "quiet": True})
        self.assertEqual(result.ambiguities, ["请确认预算"])
        self.assertEqual(scheduler.parser.audit["malformed"], 1)
        self.assertEqual(scheduler.telemetry["totalTokens"], 0)
        self.assertFalse(scheduler.errors)

    async def test_wire_base_and_locks_use_yuan(self):
        async def chunks():
            yield delta(PRICE + QUIET)
            yield DONE

        scheduler = self.make(chunks())
        scheduler.manual({"maxFen": 12345})
        await scheduler.submit(frame("499.5元，别吵"))
        result = await scheduler.drain()
        messages = self.requests[0]["messages"]
        self.assertNotIn("maxFen", str(messages))
        self.assertNotIn("minFen", str(messages))
        user = json.loads(messages[1]["content"])
        self.assertEqual(user["baseCriteria"]["maxYuan"], 123.45)
        self.assertIn("maxYuan", user["lockedFields"])
        self.assertEqual(scheduler.criteria, {"maxFen": 12345, "quiet": True})
        self.assertEqual([m["field"] for m in result.highlights], ["quiet"])
        self.assertFalse(any("maxFen" in patch for _, _, patch in self.published))

    async def test_upstream_disconnect_after_valid_field_keeps_hybrid_snapshot(self):
        async def chunks():
            yield delta(KNOB)
            raise httpx.ReadError("模拟传输中断的内部信息")

        scheduler = self.make(chunks(), group="hybrid")
        await scheduler.submit(frame("无线带旋钮"))
        await scheduler.drain()
        self.assertTrue(self.streams[0].closed.is_set())
        self.assertEqual(scheduler.criteria, {"wireless": "must", "knob": True})
        self.assertEqual(scheduler.telemetry["timeouts"], 0)
        self.assertEqual(len(scheduler.errors), 1)
        self.assertNotIn("内部信息", str(scheduler.errors))

    async def test_revised_inference_survives_delayed_usage(self):
        async def earlier():
            yield delta(QUIET)
            yield DONE

        async def revised():
            yield delta('{"f":"quiet","v":false,"w":"比较响","s":"i"}')
            yield sse({"choices": [{"finish_reason": "stop", "delta": None}]})
            await asyncio.Event().wait()

        scheduler = self.make(earlier(), revised(), group="hybrid", final_timeout=0.12)
        await scheduler.submit(frame("办公室别吵"))
        await scheduler.drain()
        self.assertTrue(scheduler.criteria["quiet"])
        await scheduler.submit({**frame("不对，想要比较响", 2), "segmentId": 1})
        await scheduler.drain()
        self.assertEqual(scheduler.telemetry["timeouts"], 1)
        self.assertEqual(scheduler.criteria, {"quiet": False})
        self.assertEqual(scheduler.result.highlights[0]["spanText"], "比较响")

    async def test_midstream_abort_manual_and_final_close_connection(self):
        async def old(paused, late):
            yield delta(PRICE)
            paused.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                if not late:
                    raise
                # 模拟取消到达时网络层仍交付了一行旧数据。
                yield delta(KNOB)
                yield DONE

        async def new():
            yield delta(QUIET)
            yield DONE

        for action in ("barge_in", "manual", "final"):
            with self.subTest(action=action):
                paused = asyncio.Event()
                scheduler = self.make(old(paused, action == "final"), new())
                await scheduler.submit(frame("499.5元，要旋钮", final=False))
                await asyncio.wait_for(paused.wait(), 1)
                self.assertEqual(scheduler.criteria, {"maxFen": 49950})
                if action == "barge_in":
                    scheduler.barge_in()
                    expected = {}
                elif action == "manual":
                    scheduler.manual({"maxFen": 42000})
                    expected = {"maxFen": 42000}
                else:
                    await scheduler.submit(frame("别吵", rev=2))
                    expected = {"quiet": True}
                await asyncio.wait_for(self.streams[0].closed.wait(), 1)
                await asyncio.wait_for(scheduler.drain(), 1)
                self.assertEqual(scheduler.criteria, expected)
                self.assertFalse(any("knob" in patch for _, _, patch in self.published))
                self.assertEqual(scheduler.telemetry["abortedCalls"], 1)
                self.assertFalse(scheduler.errors)

    async def test_hard_timeouts_preserve_rules_and_streamed_fields(self):
        async def stalled(final):
            if final:
                yield delta(KNOB)
                # 持续有字节抵达，单靠 read timeout 无法停止。
                while True:
                    await asyncio.sleep(0.01)
                    yield b": heartbeat\n\n"
            await asyncio.Event().wait()

        for final in (False, True):
            with self.subTest(final=final):
                scheduler = self.make(
                    stalled(final),
                    group="hybrid",
                    provisional_timeout=3 if final else 0.12,
                    final_timeout=0.12 if final else 3,
                )
                await scheduler.submit(frame("无线带旋钮", final=final))
                await asyncio.wait_for(scheduler.drain(), 1)
                self.assertTrue(self.streams[0].closed.is_set())
                self.assertEqual(scheduler.telemetry["timeouts"], 1)
                self.assertEqual(self.published[0][1], "rule")
                expected = {"wireless": "must"}
                if final:
                    expected["knob"] = True
                self.assertEqual(scheduler.criteria, expected)

    async def test_no_stream_collects_ndjson_once(self):
        scheduler = self.make(stream=False)
        await scheduler.submit(frame("499.5元，别吵"))
        result = await scheduler.drain()
        self.assertFalse(self.requests[0]["stream"])
        self.assertNotIn("stream_options", self.requests[0])
        self.assertEqual(result.criteria, {"maxFen": 49950, "quiet": True})
        self.assertEqual([stage for _, stage, _ in self.published], ["semantic"])
        self.assertIsNotNone(scheduler.telemetry["firstSemanticMs"])
