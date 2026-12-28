import asyncio
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from backend import seed
from backend.infrastructure.knowledge import Knowledge
from backend.infrastructure.retrieval import Embeddings, Reranker, rrf_fuse, tokens
from backend.infrastructure.store import ROOT, read_db
from backend.knowledge_build import build, export, validate
from backend.release import check_cards


class RetrievalTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.cards = build()

    def test_tokens_and_rrf(self):
        self.assertEqual(tokens("ZXQ987 75% TKL 前高"), ["zxq987", "75%", "tkl", "前", "高", "前高"])
        self.assertEqual(rrf_fuse([[1, 1, 2], [2, 3]], [1, 2]), [2, 3, 1])
        self.assertEqual(rrf_fuse([[1, 2], [2]], [2, 1], k=1), [2, 1])

        self.assertEqual(rrf_fuse([["b", "a"], ["a", "b"]]), ["b", "a"])

    def test_body_only_and_legacy(self):
        row = dict(self.cards[0], body="仅正文提及陶瓷烧制")
        old = self.cards[1].copy()
        old.pop("body")
        kb = Knowledge([old, row])
        self.assertEqual(kb.search("陶瓷烧制", "键盘"), [row])
        self.assertEqual(kb.search("dBA", "键盘")[0], old)

    async def test_scope_and_evidence(self):
        kb = Knowledge(self.cards)
        self.assertFalse(await kb.retrieve("PBT ABS", "键盘"))
        for q, expected in [("PBT 和 ABS 区别", "material"), ("线性轴触发力", "linear"),
                            ("麻将音", "mahjong"), ("会员优惠", "budget")]:
            found = await kb.retrieve(q, "键盘", cross_category=True)
            self.assertIn(expected, [c["passageId"] for c in found])
        self.assertFalse(kb.search("ZXQ987 试听", "键盘", {0: 1.0}))
        self.assertEqual(kb.search("xyz", "键盘", {0: 0.71}), self.cards[:1])
        self.assertFalse(kb.search("xyz", "键盘", {0: 0.1}))

    async def test_local_bonus_dedup_and_validity(self):
        first = self.cards[0]
        second = dict(first, category="轴体", passageId="second")
        kb = Knowledge([first, second, second, dict(first, status="draft"),
                        dict(first, passageId="old", expires="2001-01-01")])
        self.assertEqual(await kb.retrieve("试听", "轴体", cross_category=True), [second, first])

    async def test_revocation_during_rerank(self):
        revoked = set()

        def handle(req):
            data = json.loads(req.content)
            self.assertEqual(set(data), {"model", "query", "documents", "top_n"})
            revoked.add(self.cards[0]["sourceId"])
            return httpx.Response(200, json={"results": [{"index": 0}, {"index": 1}]})

        kb = Knowledge(self.cards[:2], reranker=Reranker(
            "https://example.invalid", "mock", transport=httpx.MockTransport(handle)
        ))
        with patch("backend.infrastructure.knowledge.revoked_sources", return_value=revoked):
            self.assertEqual(await kb.retrieve("试听 dBA", "键盘"), self.cards[1:2])

    async def test_rerank_protocol_and_degradation(self):
        seen = []

        def handle(req):
            seen.append(json.loads(req.content))
            results = [{"index": 1}, {"index": 0}]
            return httpx.Response(200, json={"output": {"results": results}})

        with patch.dict(os.environ, {"KEYMIND_RERANK_MODEL": "gte-rerank",
                                     "DASHSCOPE_API_KEY": "mock"}, clear=True):
            client = Reranker.configured()
        client.transport = httpx.MockTransport(handle)
        self.assertEqual(await client.rank("问", ["甲", "乙"], 2), [1, 0])
        self.assertEqual(seen[0]["parameters"], {"top_n": 2})
        self.assertEqual(seen[0]["input"]["documents"], ["甲", "乙"])

        def timeout(req):
            raise httpx.ReadTimeout("mock")

        for handler in [timeout, lambda req: httpx.Response(503),
                        lambda req: httpx.Response(200, json={"results": [{"index": -1}]})]:
            client.transport = httpx.MockTransport(handler)
            self.assertEqual(await client.rank("问", ["甲", "乙"], 2), [0, 1])

    async def test_rerank_deadline_includes_prepare_and_blocking_get(self):
        async def stalled_prepare(transport):
            await asyncio.sleep(5)

        def stalled_get(*args, **kwargs):
            time.sleep(.3)
            raise TimeoutError

        for method, stall in [("prepare", stalled_prepare), ("get", stalled_get)]:
            with self.subTest(method=method):
                ranker = Reranker("https://example.invalid", "mock", timeout=.05,
                                  transport=httpx.MockTransport(lambda r: httpx.Response(500)))
                self.addAsyncCleanup(ranker.aclose)
                with patch.object(ranker._pool, method, side_effect=stall) as blocked:
                    start = time.monotonic()
                    self.assertEqual(await ranker.rank("问", ["甲", "乙"], 2), [0, 1])
                    self.assertLess(time.monotonic() - start, .25)
                    blocked.assert_called_once()

    async def test_rerank_reuses_preinstalled_hook(self):
        ranker = Reranker("https://example.invalid", "mock", transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json={"results": [{"index": 1}]})))
        self.addAsyncCleanup(ranker.aclose)
        self.assertEqual(ranker.timeout, 1.5)
        seen = []

        async def observe(response):
            seen.append(response.status_code)

        client = ranker._pool.get(ranker.transport)
        client.event_hooks["response"].append(observe)
        self.assertEqual(await ranker.rank("问", ["甲", "乙"], 1), [1])
        self.assertIs(client, ranker._pool.get(ranker.transport))
        self.assertEqual(seen, [200])

    async def test_embedding_rate_limit_retry_and_safe_failure(self):
        for status, success, attempts in [(429, True, 2), (429, False, 3), (403, False, 1)]:
            with self.subTest(status=status, success=success):
                seen = []

                def handle(request):
                    seen.append(request.extensions["timeout"]["read"])
                    if success and len(seen) > 1:
                        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.]}]})
                    return httpx.Response(status, text="private-body")

                client = Embeddings("https://example.invalid", "mock", "private-key", httpx.MockTransport(handle))
                self.addAsyncCleanup(client.aclose)
                with patch("backend.infrastructure.retrieval.asyncio.sleep") as sleep:
                    if success:
                        self.assertEqual(await client.encode(["private-input"]), [[1.]])
                    else:
                        with self.assertRaises(httpx.HTTPStatusError) as caught:
                            await client.encode(["private-input"])
                        self.assertNotIn("private", repr(caught.exception))
                        self.assertNotIn("authorization", caught.exception.request.headers)
                        self.assertEqual(caught.exception.request.content, b"")
                        self.assertEqual(caught.exception.response.content, b"")
                    self.assertEqual(sleep.await_count, attempts - 1)
                    self.assertEqual(seen, [8.] * attempts)

    async def test_embedding_backoff_obeys_outer_timeout(self):
        seen = []

        def handle(request):
            seen.append(request)
            return httpx.Response(429)

        client = Embeddings("https://example.invalid", "mock", "fake", httpx.MockTransport(handle))
        self.addAsyncCleanup(client.aclose)
        await client.prepare()
        with self.assertRaises(TimeoutError):
            async with asyncio.timeout(.05):
                await client.encode(["query"])
        self.assertEqual(len(seen), 1)

    async def test_standard_http(self):
        requests = []

        def handle(req):
            requests.append((req.url.path, json.loads(req.content)))
            return httpx.Response(200, json={"results": [{"index": 2}, {"index": 0}]})

        client = Reranker("https://example.invalid/v1", "mock", transport=httpx.MockTransport(handle))
        self.assertEqual(await client.rank("问", ["甲", "乙", "丙"], 2), [2, 0])
        self.assertEqual(requests, [("/v1/rerank", {
            "query": "问", "documents": ["甲", "乙", "丙"], "top_n": 2, "model": "mock"
        })])

    async def test_document_cache_without_query(self):
        requests = []

        def handle(req):
            requests.append(req.url.path)
            return httpx.Response(200, json={"data": [{"index": 0, "embedding": [1., 0.]}]})

        with tempfile.TemporaryDirectory() as path:
            for body, expected in [("原文", 1), ("原文", 1), ("新正文", 2)]:
                provider = Embeddings("https://example.invalid", "mock", "", httpx.MockTransport(handle))
                kb = Knowledge([dict(self.cards[0], body=body)], provider, cache_dir=path)
                self.assertEqual(await kb._vectors((0,)), [[1., 0.]])
                self.assertEqual(requests, ["/embeddings"] * expected)

    async def test_index_cache(self):
        calls = []

        def handle(req):
            inputs = json.loads(req.content)["input"]
            calls.append(inputs)
            return httpx.Response(200, json={"data": [
                {"index": i, "embedding": [1., 0.]} for i in range(len(inputs))
            ]})

        with tempfile.TemporaryDirectory() as path:
            for model, body in [("a", "甲"), ("a", "甲"), ("b", "甲"), ("b", "乙")]:
                provider = Embeddings("https://example.invalid", model, "", httpx.MockTransport(handle))
                kb = Knowledge([dict(self.cards[0], body=body), self.cards[1]], provider,
                               cache_dir=path)
                await kb.retrieve("访客问题", "键盘")
            self.assertEqual([len(batch) for batch in calls], [2, 1, 1, 2, 1, 2, 1])
            self.assertEqual(calls[2], ["访客问题"])
            self.assertTrue(calls[5][0].endswith("乙"))
            for f in Path(path).iterdir():
                self.assertNotIn("访客问题", f.read_text())

    def test_source_rejections(self):
        for group, field, bad in [
            ("community", "summary", "主观体验"),
            ("official", "source", "https:///no-host"),
            ("official", "source", "https://bad host/data"),
            ("official", "source", "file:///local"),
        ]:
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp) / "knowledge"
                shutil.copytree(ROOT / "knowledge", directory)
                path = directory / (group + ".json")
                rows = json.loads(path.read_text("utf8"))
                rows[0][field] = bad
                path.write_text(json.dumps(rows), "utf8")
                with self.assertRaises(ValueError):
                    build(directory)

    def test_ledger_invalid_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "knowledge"
            shutil.copytree(ROOT / "knowledge", directory)
            path = directory / "sources.json"
            rows = json.loads(path.read_text("utf8"))
            original = rows[0]
            for change in [
                {"verificationStatus": "pending"}, {"verificationStatus": "blocked_or_403"},
                {"verificationStatus": "other"}, {"verifiedAt": ""}, {"verifiedAt": "2026-02-30"},
                {"verifiedAt": "9999-01-01"}, {"evidenceExcerpt": "  "}, {"publisher": ""},
                {"repoPath": "../outside#1"}, {"notes": ""}, {"sourceType": "blog"},
            ]:
                with self.subTest(change=change), self.assertRaises(ValueError):
                    path.write_text(json.dumps([original | change, *rows[1:]]), "utf8")
                    build(directory)
            for broken in [rows[1:], rows + [original]]:
                path.write_text(json.dumps(broken), "utf8")
                with self.assertRaises(ValueError):
                    build(directory)

    def test_draft_and_secondary_source_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "knowledge"
            shutil.copytree(ROOT / "knowledge", directory)
            path = directory / "official.json"
            rows = json.loads(path.read_text("utf8"))
            blocked = next(c for c in rows if c["passageId"] == "capacitive")
            self.assertEqual(blocked["status"], "draft")
            for change in [
                {"supportingSourceIds": ["unregistered"]},
                {"supportingSourceIds": [blocked["sourceId"]]},
                {"source": "https://example.invalid/other"},
            ]:
                path.write_text(json.dumps([rows[0] | change, *rows[1:]]), "utf8")
                with self.assertRaises(ValueError):
                    build(directory)
            blocked["status"] = "published"
            path.write_text(json.dumps(rows), "utf8")
            with self.assertRaises(ValueError):
                build(directory)

    async def test_encyclopedia(self):
        kb = Knowledge(self.cards)
        for question, target in [("上死区", "deadzone"), ("木鱼音", "wood"),
                                 ("Topre", "topre"), ("石子音是什么意思", "pebble")]:
            found = await kb.retrieve(question, "键帽", cross_category=True)
            self.assertIn(target, [c["passageId"] for c in found])
        for question in ["买键帽能不能分期付款", "这把键盘的保修期有多久", "键盘有赠品吗"]:
            self.assertFalse(await kb.retrieve(question, "键盘", cross_category=True))
        with patch("backend.infrastructure.knowledge.revoked_sources", return_value={"qmk-ghost"}):
            self.assertFalse(kb.valid(next(c for c in self.cards if c["passageId"] == "rollover")))

    def test_export_and_local_seed(self):
        self.assertTrue(all(c["status"] == "published" for c in self.cards))
        self.assertNotIn("capacitive", [c["passageId"] for c in self.cards])
        for bad in [dict(self.cards[0], body=""), dict(self.cards[0], simulated=True),
                    dict(self.cards[0], revoked=True), dict(self.cards[0], status="draft")]:
            with self.assertRaises(ValueError):
                validate([bad])
        with self.assertRaises(ValueError):
            validate(self.cards * 2)
        with tempfile.TemporaryDirectory() as path, patch.object(seed, "LOCAL", Path(path)):
            source = Path(path) / "knowledge.json"
            self.assertEqual(export(source), len(self.cards))
            self.assertEqual(check_cards(json.loads(source.read_text("utf8")), set()), [])
            seed.main(["--knowledge", str(source)])
            self.assertEqual(read_db(Path(path) / "sample.db")[2], self.cards)
            seed.seed()
            sample = read_db(Path(path) / "sample.db")[2]
            self.assertEqual(len(sample), 16)
            self.assertEqual(sample[0]["status"], "sample")

    async def test_embedding_client_reuse_and_concurrent_batches(self):
        clients = []
        batches = []

        class SpyTransport(httpx.AsyncBaseTransport):
            async def handle_async_request(self, request):
                data = json.loads(request.content)
                batches.append(data["input"])
                return httpx.Response(200, json={
                    "data": [
                        {"index": i, "embedding": [float(len(t)), 1.0]}
                        for i, t in enumerate(data["input"])
                    ]
                })

        provider = Embeddings("https://example.invalid/v1", "text-embedding-v4", "k", SpyTransport())
        try:
            texts = [f"t{i}" for i in range(25)]
            first = await provider.encode(texts)
            clients.append(provider._pool._client)
            second = await provider.encode(["single"])
            clients.append(provider._pool._client)
            self.assertIs(clients[0], clients[1])
            self.assertEqual(len(first), 25)
            self.assertEqual(first[0], [2.0, 1.0])
            self.assertEqual(first[-1], [3.0, 1.0])
            self.assertEqual(second, [[6.0, 1.0]])
            self.assertEqual(sorted(len(b) for b in batches), [1, 5, 10, 10])
        finally:
            await provider.aclose()

    async def test_knowledge_eval_heldout_file_and_offline(self):
        from backend.knowledge_eval import evaluate

        with tempfile.TemporaryDirectory() as tmp:
            heldout = Path(tmp) / "heldout.tsv"
            heldout.write_text("page\tpassageId\tquestion\n键盘\tmaterial\tPBT 和 ABS 区别\n", encoding="utf8")
            self.assertEqual(await evaluate(eval_path=heldout), 0)
            self.assertEqual(await evaluate(), 0)
