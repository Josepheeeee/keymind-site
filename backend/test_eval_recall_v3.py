"""E20 离线回归。只在临时副本上注入泄漏，在内存库上构造可手算的排名和卡片。"""

import json
import math
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.experimental_v3 import eval_recall as bench
from backend.experimental_v3.normalize import Normalizer
from backend.experimental_v3.recall import ProductRecallEngine
from backend.experimental_v3.schema import KEYBOARD_SCHEMA, create_schema, register_schema
from backend.experimental_v3.store import save_model, save_version
from evals.product_recall import check_ood_leakage as ood


CATALOG = bench.LOCAL / "catalog_v3.db"


@unittest.skipUnless(CATALOG.is_file(), "需要本地冻结的 experimental_v3 快照")
class LeakageTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(CATALOG.as_uri() + "?mode=ro", uri=True)
        self.addCleanup(self.db.close)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        for name in ("dev.jsonl", "blind_test.jsonl", "split_manifest.json"):
            (self.path / name).write_bytes((ood.DATA_DIR / name).read_bytes())
        self.dev, self.blind = [
            [json.loads(line) for line in (self.path / name).read_text(encoding="utf8").splitlines()]
            for name in ("dev.jsonl", "blind_test.jsonl")
        ]

    def fails(self, reason, *, verify_lock=False):
        # 摘要检查独立测试，避免仅因文件字节变化而误判内容检查有效。
        for split, rows in [("dev", self.dev), ("blind_test", self.blind)]:
            (self.path / f"{split}.jsonl").write_text(
                "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in rows), encoding="utf8")
        with self.assertRaisesRegex(ValueError, reason):
            ood.audit(self.db, self.path, verify_lock=verify_lock)

    def test_real_frozen_suite(self):
        audit = ood.audit(self.db)
        self.assertEqual(audit["cases"], {"dev": 50, "blind_test": 96})
        self.assertEqual((audit["dev_models"], audit["holdout_models"]), (74, 110))
        self.assertEqual(audit["holdout_targets"], audit["targets"]["blind_test"])
        self.assertLessEqual(audit["language"]["max_jaccard"], .55)
        self.assertEqual(audit["language"]["jargon_overlap"], [])
        self.assertEqual(audit["composition"]["switch_disambiguation"], 8)

    def test_data_lock_is_independent_of_engine_provenance(self):
        drift = {"query.py": "changed"}
        with patch.object(ood, "engine_digests", return_value=drift):
            audit = ood.audit(self.db, self.path)
            self.assertEqual(audit["engine_sha256_lf"], drift)
            self.assertIs(audit["engine_matches_frozen_stage2a"], False)
            with self.assertRaisesRegex(ValueError, "Stage 2A 引擎 SHA-256 锁失配"):
                ood.audit(self.db, self.path, verify_engine_lock=True)
        manifest = self.path / "split_manifest.json"
        frozen = json.loads(manifest.read_bytes())["engine_sha256_lf"]
        with patch.object(ood, "engine_digests", return_value=frozen):
            self.assertTrue(ood.audit(self.db, self.path, verify_engine_lock=True)["engine_matches_frozen_stage2a"])
        with patch.object(ood.hashlib, "file_digest") as digest:
            digest.return_value.hexdigest.return_value = "changed"
            with self.assertRaisesRegex(ValueError, "catalog SHA-256"):
                ood.audit(self.db, self.path)
        manifest.write_bytes(manifest.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "split_manifest.json SHA-256"):
            ood.audit(self.db, self.path)

    def test_duplicate_query_despite_punctuation(self):
        self.blind[0]["query"] = "。" + self.dev[0]["query"] + "！"
        self.fails("duplicate query")

    def test_eval_metadata_records_current_engine(self):
        with (patch.object(bench, "OfflineEncoder"), patch.object(bench, "_batch", return_value=[]),
              patch.object(bench, "summarize", return_value={})):
            metadata = bench.evaluate(CATALOG, "dev", workers=1)["metadata"]
        frozen = json.loads((self.path / "split_manifest.json").read_bytes())["engine_sha256_lf"]
        self.assertEqual(metadata["engine_sha256_lf"], ood.engine_digests())
        self.assertEqual(metadata["engine_matches_frozen_stage2a"], frozen == ood.engine_digests())

    def test_high_bigram_overlap(self):
        self.blind[-1]["query"] = self.dev[0]["query"] + "呢"
        self.fails("Jaccard")

    def test_duplicate_id_across_files(self):
        self.blind[0]["case_id"] = self.dev[0]["case_id"]
        self.fails("case_id")

    def test_vocabulary_and_scene_gates(self):
        original = self.blind[0]["query"]
        self.blind[0]["query"] = original + "Ｇａｓｋｅｔ"
        self.fails("纯场景")
        self.blind[0]["query"] = original
        self.blind[-1]["query"] += "Ｇａｓｋｅｔ"
        self.fails("jargon")

    def test_missing_positive_or_forbidden_version(self):
        for kind in ("relevant_versions", "forbidden_versions"):
            with self.subTest(kind=kind):
                row = next(c[kind][0] for c in self.blind if c[kind])
                original = row["version_id"]
                row["version_id"] = "missing"
                self.fails("version_id")
                row["version_id"] = original

    def test_model_leak_into_dev(self):
        self.dev[0]["relevant_versions"] = self.blind[0]["relevant_versions"]
        self.fails("model split")

    def test_manifest_overlap(self):
        path = self.path / "split_manifest.json"
        data = json.loads(path.read_bytes())
        data["dev_models"].append(data["holdout_models"][0])
        path.write_text(json.dumps(data), encoding="utf8")
        self.fails("model split")

    def test_insufficient_rejects(self):
        for c in self.blind:
            c["expect_reject"] = False
        self.fails("reject ratio")

    def test_insufficient_scenes(self):
        for c in self.blind:
            if c["query_type"] == "pure_scene_painpoint":
                c["query_type"] = "colloquial"
        self.fails("pure_scene_painpoint")

    def test_absent_multiswitch_proof(self):
        case = next(c for c in self.blind if c["query_type"] == "switch_disambiguation")
        case["forbidden_versions"] = []
        self.fails("多轴")

    def test_impossible_positive_and_false_rejection(self):
        self.dev[0]["expected_hard_constraints"] = {"price_fen": {"max": 0}}
        self.fails("hard constraints")
        self.dev[0]["expected_hard_constraints"] = {}
        self.blind[-1]["expected_hard_constraints"] = {"connectivity": "wireless"}
        self.fails("可确认的合格版本")

    def test_pollution_and_untraceable_quote(self):
        item = self.dev[0]["relevant_versions"][0]
        item["evidence"] += "（错引）"
        self.fails("原行不符")
        item["evidence"] += "competitor_or_noise"
        self.fails("竞品污染")

    def test_bool_is_not_a_grade(self):
        self.dev[0]["relevant_versions"][0]["grade"] = True
        self.fails("grade")

    def test_freeze_detects_even_a_format_change(self):
        self.fails("JSONL SHA-256", verify_lock=True)


class MetricTests(unittest.TestCase):
    def test_graded_recall_mrr_and_discount(self):
        ranked = ["x", "weak", "weak", "strong", "z", "last"]
        metrics = bench.ranking_metrics(ranked, {"weak": 1, "strong": 2, "last": 1})
        self.assertAlmostEqual(metrics["recall_at_5"], 2 / 3)
        self.assertEqual(metrics["recall_at_10"], 1)
        self.assertEqual(metrics["mrr"], .5)
        self.assertAlmostEqual(metrics["ndcg_at_5"],
                               (1 / math.log2(3) + 3 / math.log2(5)) / (3 + 1 / math.log2(3) + .5))

    def test_cutoffs_and_empty_targets(self):
        self.assertEqual(bench.ranking_metrics(["a"], {}), {})
        self.assertEqual(set(bench.ranking_metrics(["x"] * 10 + ["a"], {"a": 2}).values()), {0})
        self.assertEqual(bench.ranking_metrics(["a", "b"], {"a": 2, "b": 1})["ndcg_at_5"], 1)

    def test_rejection_denominator_and_macro_average(self):
        rows = []
        for ids, grades in [(["a"], {"a": 1}), ([], {"b": 2, "c": 2}), ([], {}), (["d"], {})]:
            track = dict(top10=ids, checks=[], latency_ms=len(rows) + 1, degrade_reason=None,
                         cache=None, **bench.ranking_metrics(ids, grades))
            rows.append(dict(expect_reject=not grades, parser_exact=None, tracks={"B0": track}))
        m = bench.summarize(rows, "B0")
        self.assertEqual((m["rejected"], m["negatives"], m["rejection_accuracy"]), (1, 2, .5))
        self.assertEqual((m["recall_at_5"], m["p50_ms"], m["p95_ms"]), (.5, 2, 4))
        self.assertIsNone(bench.rejection_accuracy(0, 0))
        self.assertIsNone(m["annotation_rate"])


class CardTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        create_schema(db)
        register_schema(db, "keyboard", KEYBOARD_SCHEMA)
        model = dict(model_id="fixture", brand="测试", category="keyboard", model_name="测试款",
                     data_tier="experimental_v3", aliases=[], source_video_count=0, updated_at="")
        save_model(db, model)
        normalizer = Normalizer(db, "keyboard")
        source = dict(inherited_from_model=0, source_bvid=None, source_ts=None)
        for vid, label, price, sound in [("a", "甲轴", "199元", "清脆"), ("b", "乙轴", "299元", "低沉")]:
            attrs = [dict(normalizer.attribute(k, text), **source, source_quote=None)
                     for k, text in [("价格", price), ("switch_name", label)]]
            save_version(db, model, KEYBOARD_SCHEMA, version_id=vid, label=label, attributes=attrs,
                         raw_keys=[], clips=[], switch_name_norm=label,
                         narratives=[dict(source, facet="sound_impression", text=sound, quote=sound)])
        self.snapshot = ood.Snapshot(db)
        docs = [r[0] for r in db.execute("SELECT doc_full_text FROM version_search_docs")]
        self.engine = ProductRecallEngine(db, encoder=bench.OfflineEncoder(docs),
                                          reranker=bench.OfflineReranker(), cache_path=None)
        self.addAsyncCleanup(self.engine.aclose)
        self.case = dict(query="清脆", query_type="switch_disambiguation", expected_hard_constraints={},
                         relevant_versions=[dict(version_id="a", grade=2)], forbidden_versions=[])

    async def test_direct_sql_and_forbidden_are_independent(self):
        _, card = (await self.engine.recall("清脆", "keyboard", mode="rule")).results
        card["price_min_fen"] = 1  # 不可信的返回摘要
        self.case["expected_hard_constraints"] = {"price_fen": {"max": 19900}}
        check = bench.inspect_card(self.snapshot, self.case, card, {})
        self.assertEqual(check["conflicts"], ["price_fen"])
        self.assertTrue(check["violation"])
        self.assertFalse(check["forbidden"])
        self.case.update(expected_hard_constraints={}, forbidden_versions=[dict(version_id="b")])
        check = bench.inspect_card(self.snapshot, self.case, card)
        self.assertTrue(check["violation"] and check["wrong_switch"] and check["forbidden"])
        self.assertFalse(check["contaminated"])

    async def test_missing_field_warnings_and_basis(self):
        self.case["expected_hard_constraints"] = {"connectivity": "wireless"}
        card = (await self.engine.recall("无线", "keyboard", mode="rule")).results[0]
        self.assertTrue(bench.inspect_card(self.snapshot, self.case, card)["annotated"])
        self.assertFalse(bench.inspect_card(self.snapshot, self.case, dict(card, price_basis=None))["annotated"])
        card["unknown_warnings"] = []
        check = bench.inspect_card(self.snapshot, self.case, card)
        self.assertTrue(check["needs_warning"])
        self.assertFalse(check["annotated"] or check["violation"])

    async def test_foreign_sound_and_competitor_evidence(self):
        a, b = (await self.engine.recall("清脆", "keyboard", mode="rule")).results
        a["matched_evidence"] = b["matched_evidence"]
        self.assertTrue(self.snapshot.contaminated(a))
        b["matched_evidence"]["narratives"][0]["facet"] = "competitor_or_noise"
        self.assertTrue(self.snapshot.contaminated(b))

    async def test_degradation_is_observable(self):
        with patch.object(self.engine.index.encoder, "encode", side_effect=TimeoutError):
            row = await bench._case(self.engine, self.snapshot, self.case, end_to_end=False)
        for track in ("B2", "B3", "B3+R"):
            self.assertEqual(bench.summarize([dict(row, expect_reject=False)], track)["degraded"], 1)
            self.assertEqual(row["tracks"][track]["top10"], row["tracks"]["B1"]["top10"])

    async def test_evaluation_joint_gate_and_default_rerank_model_without_network(self):
        config = dict(KEYMIND_EMBEDDING_MODEL="text-embedding-v4", DASHSCOPE_API_KEY="fake",
                      KEYMIND_RERANK_MODEL="  ")
        with (patch.object(bench, "load_config"), patch.dict("os.environ", config, clear=True),
              patch.object(bench, "ProductRecallEngine", return_value=self.engine) as factory,
              patch("httpx.AsyncClient.send", side_effect=AssertionError("离线越界")) as send):
            metadata = {}
            await bench._live(CATALOG, [], False, metadata)
            self.assertEqual(metadata["reranker"], "gte-rerank-v2")
            self.assertIs(factory.call_args.kwargs["joint_feasibility"], True)
            await bench._batch(CATALOG, [], False, self.engine.index.encoder)
            self.assertIs(factory.call_args.kwargs["joint_feasibility"], True)
            send.assert_not_called()

    async def test_live_without_configuration_stops(self):
        with patch.object(bench, "load_config"), patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(ValueError, "KEYMIND_EMBEDDING_MODEL"):
                await bench._live(CATALOG, [], False, {})

    async def test_five_offline_tracks_and_parser(self):
        with patch("httpx.AsyncClient.send", side_effect=AssertionError("离线越界")) as send:
            first = await bench._case(self.engine, self.snapshot, self.case, end_to_end=False)
            second = await bench._case(self.engine, self.snapshot, self.case, end_to_end=True)
        send.assert_not_called()
        self.assertIsNone(first["parser_exact"])
        self.assertTrue(second["parser_exact"])
        self.assertEqual(set(second["tracks"]), {"B0", "B1", "B2", "B3", "B3+R"})
        for name, row in second["tracks"].items():
            self.assertEqual(row["top10"], first["tracks"][name]["top10"])
            self.assertIsNone(row["degrade_reason"])
            self.assertEqual(len(row["checks"]), 2)

    async def test_incremental_reuse_skips_unchanged_and_shortcircuits_new_rejection(self):
        first = await bench._case(self.engine, self.snapshot, self.case, end_to_end=False)
        stats = bench.Counter()
        with (patch.object(self.engine.index.encoder, "encode", side_effect=AssertionError("不应重复编码")),
              patch.object(self.engine.reranker, "rank", side_effect=AssertionError("不应重复重排"))):
            reused = await bench._case(
                self.engine, self.snapshot, self.case, end_to_end=False,
                baseline_case=first, reuse_stats=stats,
            )
        self.assertEqual(stats["reused_all"], 1)
        self.assertEqual(reused["tracks"]["B3+R"]["top10"], first["tracks"]["B3+R"]["top10"])
        self.assertEqual(reused["tracks"]["B3+R"]["cache"], "reused")

        # 仅重算 B3+R 时，复用 B0..B3，只触发一次重排。
        rerank_calls = []
        orig_rank = self.engine.reranker.rank

        async def spy_rank(q, docs, top_n):
            rerank_calls.append(len(docs))
            return await orig_rank(q, docs, top_n)

        stats2 = bench.Counter()
        with patch.object(self.engine.reranker, "rank", side_effect=spy_rank):
            re_r = await bench._case(
                self.engine, self.snapshot, self.case, end_to_end=False,
                baseline_case=first, recompute_rerank=True, reuse_stats=stats2,
            )
        self.assertEqual(stats2["reused_with_rerank"], 1)
        self.assertEqual(len(rerank_calls), 1)
        self.assertEqual(re_r["tracks"]["B1"]["cache"], "reused")

        # 新被联合拒答拦截的空池在复用模式下直接置空且不调远程。
        impossible = dict(self.case, expected_hard_constraints={"price_fen": {"max": 100}},
                          relevant_versions=[], expect_reject=True)
        fake_baseline = dict(first, plan={"hard_constraints": {"price_fen": {"max": 100}}, "soft_query_facets": ["清脆"]})
        stats3 = bench.Counter()
        with (patch.object(self.engine.index.encoder, "encode", side_effect=AssertionError("拒答不应编码")),
              patch.object(self.engine.reranker, "rank", side_effect=AssertionError("拒答不应重排"))):
            rejected = await bench._case(
                self.engine, self.snapshot, impossible, end_to_end=False,
                baseline_case=fake_baseline, reuse_stats=stats3,
            )
        self.assertEqual(stats3["rejected_shortcircuit"], 1)
        for label in bench.TRACKS:
            self.assertEqual(rejected["tracks"][label]["top10"], [])

        # hard_constraints 变化时必须重算全部 5 路。
        changed_baseline = dict(first, plan={"hard_constraints": {"connectivity": "wired_only"}})
        stats4 = bench.Counter()
        recomputed = await bench._case(
            self.engine, self.snapshot, self.case, end_to_end=False,
            baseline_case=changed_baseline, reuse_stats=stats4,
        )
        self.assertEqual(stats4["recomputed"], 1)
        self.assertEqual(recomputed["tracks"]["B3+R"]["cache"], "memory")

    async def test_cached_reranker_hits_on_identical_digest_and_hides_raw_text(self):
        calls = []

        class StubRanker:
            model = "stub-rerank-v1"

            async def rank(self, query, docs, top_n):
                calls.append((query, tuple(docs), top_n))
                return list(reversed(range(len(docs))))

        with tempfile.TemporaryDirectory() as tmp:
            cache_file = Path(tmp) / "rerank_cache.sqlite3"
            cached = bench._CachedReranker(StubRanker(), cache_file)
            first = await cached.rank("静音办公", ["文档A", "文档B"], 2)
            second = await cached.rank("静音办公", ["文档A", "文档B"], 2)
            third = await cached.rank("静音办公", ["文档A", "文档C"], 2)
            self.assertEqual(first, [1, 0])
            self.assertEqual(second, [1, 0])
            self.assertEqual(third, [1, 0])
            self.assertEqual((cached.hits, cached.misses, len(calls)), (1, 2, 2))
            raw = cache_file.read_bytes()
            self.assertNotIn("静音办公".encode(), raw)
            self.assertNotIn("文档A".encode(), raw)
