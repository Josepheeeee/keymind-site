"""E19 纯本地回归。HTTP 只接 MockTransport，命令行缺密钥测试使用空变量。"""

import asyncio
import hashlib
import json
import os
import secrets
import subprocess
import sys
import tempfile
import unittest
from itertools import pairwise
from pathlib import Path
from unittest.mock import patch

import httpx

from docs.experiments.E19.evaluate import (
    HERE,
    ReplayClock,
    evaluate,
    load_cases,
    replay,
    score,
)
from docs.experiments.E19.parsers import (
    GROUPS,
    LiveClient,
    MockClient,
    SemanticError,
    SemanticParser,
    SemanticResult,
    aligned,
    merge,
    usage,
    valid_value,
)
from docs.experiments.E19.scheduler import SkydiveSemanticScheduler
from docs.experiments.E19.schema import (
    SCHEMA_REGISTRY,
    CategorySchema,
    FieldSpec,
    render_schema_prompt,
)

KEYBOARD = SCHEMA_REGISTRY["keyboard"]


def frame(rev, text, final=False, sid=0):
    return {
        "revision": rev,
        "segmentId": sid,
        "text": text,
        "isFinal": final,
        "timestampMs": rev * 10,
    }


def mark(key, word, start=0, source="explicit"):
    return {
        "field": key,
        "spanText": word,
        "start": start,
        "end": start + len(word),
        "source": source,
    }


class BlockFirst(MockClient):
    """第一份返回由测试释放，模拟传输层吞掉取消信号。"""

    def __init__(self):
        super().__init__()
        self.calls = []
        self.release = asyncio.Event()

    async def complete(self, schema, prompt, text, base, locked):
        self.calls.append(text)
        if len(self.calls) == 1:
            try:
                await self.release.wait()
            except asyncio.CancelledError:
                await self.release.wait()
        return await super().complete(schema, prompt, text, base, locked)


class SchemaAndParserTests(unittest.IsolatedAsyncioTestCase):
    async def test_opposite_fields_respect_base_locks_and_semantic_corrections(self):
        class Exclude(MockClient):
            async def complete(self, *args):
                return {
                    "criteriaPatch": {"excludeColors": ["红"]},
                    "highlights": [mark("excludeColors", "别给我红色")],
                    "ambiguities": [],
                }, usage()

        parser = SemanticParser(KEYBOARD, "hybrid", Exclude())
        result = await parser.parse("别给我红色")
        self.assertEqual(result.criteria, {"excludeColors": ["红"]})
        self.assertEqual([m["field"] for m in result.highlights], ["excludeColors"])
        for group in GROUPS:
            parser = SemanticParser(KEYBOARD, group)
            result = await parser.parse("不要红色", {"colors": ["红", "蓝"]})
            self.assertEqual(result.criteria, {"colors": ["蓝"], "excludeColors": ["红"]})
            locked = await parser.parse("不要红色", {"colors": ["红"]}, ["colors"])
            self.assertEqual(locked.criteria, {})
            self.assertEqual(locked.highlights, [])
            self.assertTrue(locked.ambiguities)

    def test_registry_and_prompt(self):
        for category, size in (("keyboard", 27), ("switch", 13), ("keycap", 10), ("mouse", 12)):
            schema = SCHEMA_REGISTRY[category]
            self.assertGreaterEqual(len(schema.fields), size)
            prompt = render_schema_prompt(schema)
            for key, spec in schema.fields.items():
                self.assertIn(key + " " + spec.kind, prompt)
                if spec.exclude:
                    self.assertEqual(schema.fields[spec.exclude].kind, "list")
                for value in spec.hints.values():
                    self.assertTrue(valid_value(spec, value), key)
            for term in (
                "criteriaPatch",
                "spanText",
                "inferred",
                "explicit",
                "null",
                "ambiguities",
            ):
                self.assertIn(term, prompt)
        self.assertNotIn("weightMaxG", render_schema_prompt(KEYBOARD))
        self.assertFalse(SCHEMA_REGISTRY["mouse"].rules)

    async def test_new_101_field_category_by_declaration_only(self):
        fields = {f"option{i}": FieldSpec(f"选项{i}", "bool") for i in range(100)}
        fields["thickness"] = FieldSpec("厚度", "number", units={"毫米": 1})
        new = CategorySchema("deskmat", fields)
        self.assertIn("option99", render_schema_prompt(new))
        self.assertNotIn("layout", render_schema_prompt(new))
        with patch.dict(SCHEMA_REGISTRY, deskmat=new):
            case = {"id": "new", "category": "deskmat", "text": "桌垫2.5毫米", "tags": []}
            for group in GROUPS:
                row = await replay(case, group)
                self.assertEqual(row["criteria"], {} if group == "rule" else {"thickness": 2.5})
                self.assertEqual(row["telemetry"]["llmCalls"], int(group != "rule"))

    async def test_explicit_budget_layout_and_boundaries(self):
        parser = SemanticParser(KEYBOARD, "rule")
        for text, expected in [
            ("低于五百块", {"maxFen": 50000}),
            ("少于499.99元", {"maxFen": 49999}),
            ("300~500元", {"minFen": 30000, "maxFen": 50000}),
            ("高于200，改到四百五", {"minFen": 20000, "maxFen": 45000}),
            ("975配列", {}),
            ("改成75配列", {"layout": "75%"}),
            ("至少4000mAh", {}),
            ("87键点击轴", {"layout": "TKL", "switchType": "clicky"}),
            ("蓝色不要红色不要静音轴", {"colors": ["蓝"], "excludeColors": ["红"], "quiet": False}),
            ("不要点击轴，不要无线", {"excludeSwitchTypes": ["clicky"], "wireless": "wired_only"}),
            ("必须无线，取消无线", {"wireless": None}),
        ]:
            with self.subTest(text=text):
                result = await parser.parse(text)
                self.assertEqual(result.criteria, expected)
                self.assertTrue(all(aligned(text, m) for m in result.highlights))
        self.assertTrue((await parser.parse("预算无线")).ambiguities)
        self.assertTrue((await parser.parse("500左右")).ambiguities)

    async def test_semantic_sources_and_fallback(self):
        text = "🎧敲起来比较响的键盘，要线性轴"
        parser = SemanticParser(KEYBOARD, "hybrid")
        fast, needed = parser.fast_path(text)
        self.assertTrue(needed)
        self.assertEqual(fast.criteria, {"switchType": "linear"})
        result = await parser.parse(text)
        self.assertEqual(result.criteria, {"switchType": "linear", "quiet": False})
        self.assertEqual(
            {m["field"]: m["source"] for m in result.highlights},
            {"quiet": "inferred", "switchType": "explicit"},
        )
        self.assertTrue(all(aligned(text, m) for m in result.highlights))
        self.assertTrue(parser.fast_path("不要红色")[1])
        self.assertFalse(parser.fast_path("小于500块，75配列")[1])
        self.assertEqual(SemanticParser(KEYBOARD, "pure_llm").fast_path("75%"), (None, True))

    def test_hybrid_explicit_correction_overrides_rule_but_inference_cannot(self):
        fast = SemanticResult({"quiet": True}, [mark("quiet", "静音轴")])
        semantic = SemanticResult({"quiet": False}, [mark("quiet", "比较响", source="inferred")])
        self.assertTrue(merge(fast, semantic).criteria["quiet"])
        semantic.highlights = [mark("quiet", "不要静音轴")]
        merged = merge(fast, semantic)
        self.assertFalse(merged.criteria["quiet"])
        self.assertEqual(merged.highlights, semantic.highlights)

    async def test_reject_bad_values_unanchored_and_ambiguous_spans(self):
        class Wrong(MockClient):
            async def complete(self, *args):
                return {
                    "criteriaPatch": {
                        "quiet": True,
                        "layout": "3%",
                        "numpad": 1,
                        "hidden": "x",
                        "wireless": "must",
                        "maxFen": 30000,
                        "knob": True,
                        "hotSwap": True,
                        "screen": True,
                    },
                    "highlights": [
                        mark("quiet", "安静", -1),
                        mark("layout", "3%"),
                        mark("numpad", "数字区"),
                        mark("hidden", "安静"),
                        mark("wireless", "无线", 999),
                        mark("maxFen", "没说过"),
                        mark("knob", "旋钮", source="unknown"),
                        mark("screen", "屏幕"),
                        None,
                        {"field": []},
                    ],
                    "ambiguities": [],
                }, usage(11, 2)

        parser = SemanticParser(KEYBOARD, "pure_llm", Wrong())
        text = "🎹安静3%数字区无线无线旋钮屏幕"
        result = await parser.parse(text, lockedFields={"screen"})
        self.assertEqual(result.criteria, {"quiet": True})
        self.assertEqual(result.highlights, [mark("quiet", "安静", 1)])
        self.assertEqual(parser.audit["repaired"], 1)
        self.assertGreater(parser.audit["rejected"], 0)
        for bad in (
            mark("x", "", 0),
            mark("x", "无", -1),
            mark("x", "错", 0),
            {"start": False, "end": 1, "spanText": "🎹"},
            mark("x", "幕", len(text)),
        ):
            self.assertFalse(aligned(text, bad))


class SchedulerTests(unittest.IsolatedAsyncioTestCase):
    async def test_hybrid_preserves_confirmed_inference_while_next_segment_is_pending(self):
        scheduler = SkydiveSemanticScheduler(SemanticParser(KEYBOARD, "hybrid"))
        await scheduler.submit(frame(1, "办公室别吵", True))
        await scheduler.drain()
        await scheduler.submit(frame(2, "无线", True, 1))
        self.assertEqual(scheduler.criteria, {"quiet": True, "wireless": "must"})
        await scheduler.drain()
        self.assertEqual(scheduler.criteria, {"quiet": True, "wireless": "must"})

    async def test_failed_final_cannot_republish_old_draft(self):
        class FailOnFinal(MockClient):
            async def complete(self, schema, prompt, text, base, locked):
                if text.endswith("静音轴"):
                    raise SemanticError("HTTP 500", usage(3))
                return await super().complete(schema, prompt, text, base, locked)

        scheduler = self.make(FailOnFinal())
        await scheduler.submit(frame(1, "75配列", True))
        await scheduler.drain()
        await scheduler.submit(frame(2, "无线", sid=1))
        await scheduler.drain()
        self.assertIn("wireless", scheduler.criteria)
        await scheduler.submit(frame(3, "静音轴", True, sid=1))
        result = await scheduler.drain()
        self.assertEqual(scheduler.criteria, {"layout": "75%"})
        self.assertTrue(all(aligned(scheduler.transcript, m) for m in result.highlights))
        self.assertIsNone(scheduler.telemetry["finalToResultMs"])
        self.assertEqual(scheduler.errors, [{"revision": 3, "reason": "HTTP 500"}])

    def make(self, client, **options):
        return SkydiveSemanticScheduler(
            SemanticParser(KEYBOARD, "pure_llm", client), debounce_ms=0, **options
        )

    async def test_five_partials_one_pending_and_stale_drop(self):
        client = BlockFirst()
        scheduler = self.make(client, budget=10)
        await scheduler.submit(frame(1, "无线"))
        for rev in range(2, 7):
            await scheduler.submit(frame(rev, f"无线，{rev}00元"))
        self.assertEqual(client.calls, ["无线"])
        client.release.set()
        await scheduler.drain()
        self.assertEqual(client.calls, ["无线", "无线，600元"])
        self.assertEqual(scheduler.telemetry["coalesced"], 4)
        self.assertEqual(scheduler.telemetry["staleDrops"], 1)
        self.assertEqual(scheduler.telemetry["abortedCalls"], 0)
        self.assertEqual(scheduler.criteria["maxFen"], 60000)

    async def test_final_preempts_uncooperative_request_and_pending(self):
        client = BlockFirst()
        scheduler = self.make(client)
        await scheduler.submit(frame(1, "无线"))
        await scheduler.submit(frame(2, "无线500元"))
        await scheduler.submit(frame(3, "有点吵，450元", True))
        await asyncio.sleep(0)
        self.assertEqual(scheduler.criteria, {"maxFen": 45000})
        client.release.set()
        await scheduler.drain()
        self.assertEqual(client.calls, ["无线", "有点吵，450元"])
        self.assertEqual(scheduler.criteria, {"maxFen": 45000})
        self.assertEqual(scheduler.telemetry["abortedCalls"], 1)
        self.assertEqual(scheduler.telemetry["staleDrops"], 1)
        self.assertGreater(scheduler.telemetry["completionTokens"], 0)

    async def test_manual_clear_lock_and_revision(self):
        client = BlockFirst()
        scheduler = self.make(client, baseCriteria={"wireless": "must"}, criteriaRevision=12)
        await scheduler.submit(frame(1, "无线500元"))
        scheduler.manual({"maxFen": 32000, "wireless": None})
        client.release.set()
        await scheduler.drain()
        self.assertEqual(scheduler.criteriaRevision, 13)
        self.assertEqual(scheduler.telemetry["staleDrops"], 1)
        await scheduler.submit(frame(2, "无线450元旋钮", True))
        result = await scheduler.drain()
        self.assertEqual(scheduler.criteria, {"maxFen": 32000, "knob": True})
        self.assertEqual({m["field"] for m in result.highlights}, {"knob"})
        self.assertEqual(scheduler.criteriaRevision, 13)

    async def test_barge_in_drops_old_segment_and_out_of_order_frames(self):
        client = BlockFirst()
        scheduler = self.make(client)
        await scheduler.submit(frame(1, "无线"))
        scheduler.barge_in()
        await scheduler.submit(frame(3, "段落轴", True, 1))
        await scheduler.submit(frame(2, "500元", True, 2))
        await scheduler.submit(frame(4, "无线", True, 0))
        client.release.set()
        await scheduler.drain()
        self.assertEqual(scheduler.transcript, "段落轴")
        self.assertEqual(scheduler.criteria, {"switchType": "tactile"})

    async def test_filler_suffix_and_bare_number_do_not_consume_quota(self):
        clock = ReplayClock()
        scheduler = SkydiveSemanticScheduler(
            SemanticParser(KEYBOARD, "pure_llm", MockClient(clock.sleep, 90)),
            clock=clock,
            budget=1,
        )
        for rev, text in enumerate(["呃，然后还有就是", "500", "改到四百", "改到四百五"], 1):
            await scheduler.submit(frame(rev, text))
            await clock.advance(rev * 300)
        self.assertEqual(scheduler.telemetry["llmCalls"], 0)
        await scheduler.submit(frame(5, "无线"))
        await clock.advance(1300)
        await scheduler.submit(frame(6, "无线，呃，然后还有就是"))
        await clock.advance(1380)
        self.assertEqual(scheduler.telemetry["llmCalls"], 1)
        await clock.advance(1500)
        self.assertEqual(scheduler.criteria, {"wireless": "must"})
        await scheduler.submit(frame(7, "无线500元"))
        await clock.advance(2000)
        self.assertEqual(scheduler.telemetry["llmCalls"], 1)
        await scheduler.submit(frame(8, "取消无线，改到450", True))
        await clock.advance()
        await scheduler.drain()
        self.assertEqual(scheduler.telemetry["llmCalls"], 2)
        self.assertEqual(scheduler.telemetry["finalToResultMs"], 90)
        self.assertEqual(scheduler.criteria, {"maxFen": 45000})

    async def test_debounce_latest_only_and_budget_reset(self):
        clock = ReplayClock()
        scheduler = SkydiveSemanticScheduler(
            SemanticParser(KEYBOARD, "pure_llm", MockClient(clock.sleep, 50)),
            clock=clock,
            budget=1,
        )
        await scheduler.submit(frame(1, "线性轴"))
        await clock.advance(100)
        await scheduler.submit(frame(2, "线性轴无线"))
        await clock.advance(279)
        self.assertEqual(scheduler.telemetry["llmCalls"], 0)
        await clock.advance(331)
        self.assertEqual(scheduler.telemetry["firstUsefulMs"], 330)
        await scheduler.submit(frame(3, "线性轴无线", True))
        await clock.advance(400)
        await scheduler.submit(frame(4, "静音轴", sid=1))
        await clock.advance()
        await scheduler.drain()
        self.assertEqual(scheduler.telemetry["llmCalls"], 3)
        self.assertEqual(
            scheduler.criteria, {"quiet": True, "switchType": "linear", "wireless": "must"}
        )

    async def test_hybrid_publishes_immediately_before_slow_enrichment(self):
        client = BlockFirst()
        seen = []
        scheduler = SkydiveSemanticScheduler(
            SemanticParser(KEYBOARD, "hybrid", client),
            on_result=lambda *args: seen.append(args[2]),
        )
        fast = await scheduler.submit(frame(1, "无线，办公室别吵", True))
        self.assertEqual(fast.criteria, {"wireless": "must"})
        self.assertEqual(seen, ["rule"])
        client.release.set()
        await scheduler.drain()
        self.assertEqual(seen, ["rule", "semantic"])
        self.assertEqual(scheduler.criteria, {"wireless": "must", "quiet": True})


class ReplayTests(unittest.IsolatedAsyncioTestCase):
    async def test_unchanged_base_not_counted_as_predicted(self):
        case = {
            "id": "base",
            "tags": [],
            "category": "keyboard",
            "text": "500块",
            "baseCriteria": {"quiet": True},
            "expected": {"maxFen": 50000, "quiet": True},
        }
        row = await replay(case, "hybrid")
        self.assertTrue(score(case, row)["passed"])
        self.assertEqual(score(case, row)["gold"], 1)

    async def test_real_timeline_all_groups(self):
        case = next(c for c in load_cases() if c["id"] == "REAL-01")
        frames = case["frames"]
        self.assertEqual(len(frames), 41)
        # 固定匿名回放的五字段内容。即使没有原始日志，修改任何一帧也能发现。
        encoded = json.dumps(frames, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        self.assertEqual(
            hashlib.sha256(encoded.encode()).hexdigest(),
            "cf7474bd635ca69bece7004fa55604675ee7210c8c73fa11f46bae5df8bfb5a5",
        )
        self.assertEqual(sum(f["isFinal"] for f in frames), 6)
        self.assertEqual([f["revision"] for f in frames], list(range(1, 42)))
        self.assertEqual(frames[0]["timestampMs"], 0)
        self.assertEqual(frames[-1]["timestampMs"], 28701.238)
        self.assertTrue(all(set(f) == set(frame(1, "")) for f in frames))
        self.assertTrue(all(a["timestampMs"] < b["timestampMs"] for a, b in pairwise(frames)))
        text = "，".join(f["text"] for f in frames if f["isFinal"])
        for term in (
            "75配列",
            "线性轴",
            "75%",
            "低于500块",
            "うん。",
            "小于500块",
            "静音轴",
            "无线",
        ):
            self.assertIn(term, text)
        for group in GROUPS:
            row = await replay(case, group)
            self.assertEqual(row, await replay(case, group))
            self.assertEqual(row["text"], text)
            self.assertTrue(score(case, row)["passed"])
            self.assertLessEqual(row["telemetry"]["llmCalls"], 12)
            self.assertTrue(all(aligned(text, m) for m in row["highlights"]))
            self.assertLess(row["telemetry"]["firstUsefulMs"], frames[-1]["timestampMs"])

    async def test_all_cases_and_metrics(self):
        cases = load_cases()
        self.assertGreaterEqual(len(cases), 30)
        self.assertEqual(len({c["id"] for c in cases}), len(cases))
        report = await evaluate(cases, GROUPS)
        for group, data in report["groups"].items():
            summary = data["summary"]
            self.assertEqual(summary["errors"], 0)
            self.assertEqual(summary["fillerFalseTrigger"]["hits"], 0)
            self.assertEqual(summary["alignment"]["rate"], 1)
            self.assertGreaterEqual(summary["mouse"]["n"], 6)
            self.assertEqual(
                summary["totalTokens"], summary["promptTokens"] + summary["completionTokens"]
            )
            if group == "rule":
                self.assertEqual(summary["llmCalls"], 0)
                self.assertEqual(summary["mouse"]["hits"], 0)
                self.assertEqual(summary["vague"]["hits"], 0)
                self.assertGreater(summary["passed"]["hits"], 0)
            else:
                failed = [r["id"] for r in data["cases"] if not r["score"]["passed"]]
                self.assertEqual(failed, [])
                self.assertEqual(summary["inferred"]["rate"], 1)
                self.assertGreater(summary["abortedCalls"], 0)
            if group == "pure_llm":
                self.assertEqual(summary["ruleHits"], 0)

    async def test_scoring_requires_clear_and_correct_source(self):
        cases = {c["id"]: c for c in load_cases()}
        case = cases["KB-19"]
        row = await replay(case, "hybrid")
        self.assertTrue(score(case, row)["passed"])
        row["criteriaPatch"].pop("wireless")
        self.assertFalse(score(case, row)["passed"])
        case = cases["KB-08"]
        row = await replay(case, "pure_llm")
        row["highlights"][0]["source"] = "explicit"
        result = score(case, row)
        self.assertTrue(result["vagueHit"])
        self.assertFalse(result["passed"])
        self.assertLess(result["inferredCorrect"], result["inferredTotal"])


class LiveAndCliTests(unittest.IsolatedAsyncioTestCase):
    async def test_provider_request_shape_and_usage_without_network(self):
        env = "E19_UNIT_TEST_KEY"
        key = secrets.token_hex()

        def respond(request):
            self.assertEqual(request.headers["authorization"], "Bearer " + key)
            self.assertTrue(request.url.path.endswith("/chat/completions"))
            body = json.loads(request.content)
            self.assertEqual(body["temperature"], 0)
            self.assertEqual(body["response_format"]["type"], "json_object")
            self.assertEqual(json.loads(body["messages"][1]["content"])["text"], "无线")
            if body["model"] == "deepseek-flash":
                self.assertEqual(body["thinking"]["type"], "disabled")
            elif body["model"] == "qwen-flash":
                self.assertFalse(body["enable_thinking"])
            else:
                self.assertNotIn("thinking", body)
                self.assertNotIn("enable_thinking", body)
            content = {
                "criteriaPatch": {"wireless": "must"},
                "highlights": [mark("wireless", "无线")],
                "ambiguities": [],
            }
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": json.dumps(content)}}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 20},
                },
            )

        with patch.dict(os.environ, {env: key}):
            for provider in ("deepseek", "dashscope", "custom"):
                options = (
                    {"base_url": "https://example.invalid/v1", "model": "tiny"}
                    if provider == "custom"
                    else {}
                )
                client = LiveClient(
                    provider, api_key_env=env, transport=httpx.MockTransport(respond), **options
                )
                try:
                    with patch("docs.experiments.E19.parsers.extract", side_effect=AssertionError):
                        result = await SemanticParser(KEYBOARD, "pure_llm", client).parse("无线")
                    self.assertEqual(result.tokens, usage(100, 20))
                    self.assertEqual(result.criteria, {"wireless": "must"})
                finally:
                    await client.aclose()

    async def test_bad_provider_response_redaction_and_accounting(self):
        env = "E19_UNIT_TEST_KEY"
        key = secrets.token_hex()
        with patch.dict(os.environ, {env: key}):
            for response in (
                httpx.Response(401, text=key),
                httpx.Response(
                    200,
                    json={
                        "choices": [{"message": {"content": key}}],
                        "usage": {"prompt_tokens": 8},
                    },
                ),
            ):
                client = LiveClient(
                    "deepseek",
                    api_key_env=env,
                    transport=httpx.MockTransport(lambda _, r=response: r),
                )
                try:
                    with self.assertRaises(SemanticError) as raised:
                        await SemanticParser(KEYBOARD, "pure_llm", client).parse("无线")
                    self.assertNotIn(key, str(raised.exception))
                    self.assertEqual(
                        raised.exception.tokens["promptTokens"], 8 if response.is_success else 0
                    )
                finally:
                    await client.aclose()

    def cli(self, *args):
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env.pop("E19_TEST_MISSING", None)
        return subprocess.run(
            [sys.executable, "-m", "docs.experiments.E19.evaluate", *args],
            cwd=HERE.parents[2],
            env=env,
            capture_output=True,
            check=False,
            encoding="utf-8",
            timeout=15,
        )

    def test_missing_key_is_clean_error(self):
        process = self.cli("--live", "--api-key-env", "E19_TEST_MISSING")
        self.assertEqual(process.returncode, 2)
        self.assertIn("缺少环境变量 E19_TEST_MISSING", process.stderr)
        self.assertNotIn("Traceback", process.stderr)

    def test_offline_subset_and_output(self):
        with tempfile.TemporaryDirectory() as path:
            process = self.cli("--groups", "hybrid", "--cases", "MS-01,KB-23", "--out-dir", path)
            self.assertEqual(process.returncode, 0, process.stderr)
            report = json.loads(Path(path, "report.json").read_text(encoding="utf-8"))
            self.assertFalse(report["live"])
            self.assertEqual(list(report["groups"]), ["hybrid"])
            self.assertEqual(report["groups"]["hybrid"]["summary"]["passed"]["hits"], 2)
            self.assertIn("零代码鼠标", Path(path, "report.md").read_text(encoding="utf-8"))
        self.assertEqual(self.cli("--cases", "typo").returncode, 2)
