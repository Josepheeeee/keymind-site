"""Stage 2A 仅用离线提供方、模拟 HTTP 和只读台账。"""

import asyncio
import json
import os
import sqlite3
import tempfile
import unittest
from dataclasses import asdict
from itertools import combinations
from pathlib import Path
from unittest.mock import patch

import httpx

from backend.experimental_v3.ingest import ingest_product
from backend.experimental_v3.normalize import Normalizer
from backend.experimental_v3.recall import (
    AttributeSchemaRetriever, ProductRecallEngine, QueryParser, QueryPlan,
    compact_rerank_doc,
)
from backend.experimental_v3.schema import Field, KEYBOARD_SCHEMA, create_schema, register_schema
from backend.experimental_v3.store import save_model, save_version
from backend.infrastructure.retrieval import Embeddings, Reranker
from backend.test_catalog_v3 import block, product, spec


MOUSE = {
    "dpi_max": Field("最高分辨率", "number", "dpi", aliases=("最高DPI",)),
    "weight_g": Field("重量", "number", "g", True, aliases=("净重",)),
    "grip_style": Field("握法", "enum", enum_values=("趴握", "抓握")),
}

WIRELESS_QUERY = "500以内，必须无线，麻将音"
INFEASIBLE_QUERY = "50元以内，铝合金三模静音键盘"


class CatalogCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        create_schema(self.db)
        register_schema(self.db, "keyboard", KEYBOARD_SCHEMA)
        register_schema(self.db, "mouse", MOUSE)

    def add_versions(self, category, variants):
        normalizer = Normalizer(self.db, category)
        model = dict(model_id=category, category=category, brand="示例", model_name="样机", aliases=[],
                     data_tier="experimental_v3", source_video_count=1, updated_at="2026")
        save_model(self.db, model)
        for i, variant in enumerate(variants):
            rows = [dict(normalizer.attribute(k, v), source_bvid="BV1", source_quote=v,
                         source_ts="0-1", inherited_from_model=0) for k, v in variant.items()]
            save_version(self.db, model, normalizer.fields, version_id=f"{category}{i}", label=str(i),
                         attributes=rows, narratives=[], clips=[], raw_keys=[])


class ParserTests(CatalogCase):
    async def test_budget_comparisons_and_soft_preferences(self):
        parser = QueryParser(self.db)
        for bound, phrases in [
            ("max", ("不要超", "别超过", "不超过", "最多", "至多", "低于", "小于")),
            ("min", ("高于", "大于", "至少", "不低于")),
        ]:
            for phrase in phrases:
                with self.subTest(phrase=phrase):
                    plan = await parser.parse(phrase + "400", "keyboard")
                    self.assertEqual(plan.hard_constraints, {"price_fen": {bound: 40000}})
                    self.assertEqual(plan.soft_query_facets, [])
        for phrase in ("静音一点", "安静一点", "稍微静音", "最好静音一点"):
            with self.subTest(phrase=phrase):
                plan = await parser.parse("不要超400，带小键盘，办公室用" + phrase, "keyboard")
                self.assertEqual(plan.hard_constraints, {"price_fen": {"max": 40000}, "has_numpad": True})
                self.assertEqual(plan.soft_query_facets, ["办公室用" + phrase])
        self.assertEqual((await parser.parse("必须静音", "keyboard")).hard_constraints, {"quiet_flag": True})

    async def test_standalone_aluminum_and_explicit_part(self):
        parser = QueryParser(self.db)
        for phrase, key in [("铝合金", "case_material"), ("全铝", "case_material"),
                            ("铝合金外壳", "case_material"), ("铝合金定位板", "plate_material"),
                            ("定位板为铝合金", "plate_material"), ("全铝定位板", "plate_material"),
                            ("铝合金 定位板", "plate_material"), ("定位板 为 铝合金", "plate_material")]:
            with self.subTest(phrase=phrase):
                plan = await parser.parse(phrase, "keyboard")
                self.assertEqual(plan.hard_constraints, {key: "aluminum"})
                self.assertEqual(plan.soft_query_facets, [])
        plan = await parser.parse(INFEASIBLE_QUERY, "keyboard")
        self.assertEqual(plan.hard_constraints, dict(price_fen={"max": 5000}, case_material="aluminum",
                                                     connectivity="tri_mode", quiet_flag=True))

    def test_pin_and_bm25_top_k_are_category_scoped(self):
        register_schema(self.db, "mouse", {
            f"other_{i}": Field("其他参数", "text") for i in range(10_000 - len(MOUSE))
        })
        index = AttributeSchemaRetriever(self.db)
        self.assertEqual(set(index.retrieve("mouse", "偏爱抓握", top_k=1)), {"weight_g", "grip_style"})
        self.assertEqual(set(index.retrieve("mouse", "最高DPI", top_k=1)), {"weight_g", "dpi_max"})
        self.assertEqual(set(index.retrieve("keyboard", "任意", top_k=0)),
                         {k for k, f in KEYBOARD_SCHEMA.items() if f.is_core_pin})
        self.assertEqual(index.retrieve("absent", "抓握"), {})

    async def test_offline_ranges_corrections_and_subjective_text(self):
        parser = QueryParser(self.db)
        for text, expected in [
            ("预算300到500，本来想要有线算了还是无线", dict(price_fen={"min": 30000, "max": 50000},
                                                       connectivity="wireless")),
            ("500以内，不要无线", dict(price_fen={"max": 50000}, connectivity="wired_only")),
            ("不超400，非静音轴，不带数字区", dict(price_fen={"max": 40000}, quiet_flag=False, has_numpad=False)),
            ("399.99元以内，三模，98%配列，有数字区，铝合金外壳，必须静音轴",
             dict(price_fen={"max": 39999}, connectivity="tri_mode", layout_pct=98,
                  has_numpad=True, case_material="aluminum", quiet_flag=True)),
            ("无线，改成纯有线", dict(connectivity="wired_only")),
            ("不要有线，75配列", dict(connectivity="wireless", layout_pct=75)),
            ("前高不超20mm", dict(front_height_mm={"max": 20})),
            ("ZXQ987，麻将音，按久了不累", {}),
        ]:
            with self.subTest(text=text):
                plan = await parser.parse(text, "keyboard")
                self.assertEqual(plan.parser_mode, "offline")
                self.assertEqual(plan.hard_constraints, expected)
        plan = await parser.parse("不超400，麻将音，按久了不累", "keyboard")
        self.assertEqual(plan.soft_query_facets, ["麻将音", "按久了不累"])
        plan = await parser.parse("500以内，必须无线，最好静音一点，麻将音", "keyboard")
        self.assertEqual(plan.hard_constraints, dict(price_fen={"max": 50000}, connectivity="wireless"))
        self.assertEqual(plan.soft_query_facets, ["最好静音一点", "麻将音"])
        plan = await parser.parse("无线，预算499.99元，改到400，取消无线", "keyboard")
        self.assertEqual(plan.hard_constraints, dict(price_fen={"max": 40000}))
        mouse = await parser.parse("净重不超60g，至少16000dpi，抓握", "mouse")
        self.assertEqual(mouse.hard_constraints,
                         dict(weight_g={"max": 60}, dpi_max={"min": 16000}, grip_style="抓握"))

    async def test_live_json_with_mock_transport_and_safe_fallback(self):
        seen = []

        def handle(request):
            seen.append(request)
            content = dict(hard_constraints={"grip_style": "抓握"}, soft_query_facets=["久用不累"])
            if len(seen) > 1:
                content["hard_constraints"]["invented"] = "invalid"
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(content)}}]})

        config = dict(KEYMIND_MODEL="deepseek-flash", KEYMIND_API_KEY="fake",
                      KEYMIND_MODEL_URL="https://example.invalid/v1")
        with patch.dict(os.environ, config, clear=True):
            parser = QueryParser(self.db, live=True, transport=httpx.MockTransport(handle))
            self.addAsyncCleanup(parser.aclose)
            plan = await parser.parse("抓握，久用不累", "mouse")
            self.assertEqual(plan.parser_mode, "live")
            self.assertEqual(plan.hard_constraints, {"grip_style": "抓握"})
            self.assertEqual(plan.soft_query_facets, ["久用不累"])
            self.assertEqual(seen[0].url.path, "/v1/chat/completions")
            body = json.loads(seen[0].content)
            self.assertEqual(body["response_format"]["type"], "json_object")
            prompt = str(body["messages"])
            self.assertIn("grip_style", prompt)
            self.assertNotIn("layout_pct", prompt)
            fallback = await parser.parse("抓握", "mouse")
            self.assertEqual(fallback.parser_mode, "offline")
            self.assertEqual(fallback.hard_constraints, {"grip_style": "抓握"})
        with patch.dict(os.environ, {}, clear=True):
            parser = QueryParser(self.db, live=True, transport=httpx.MockTransport(handle))
            self.assertEqual((await parser.parse("抓握", "mouse")).parser_mode, "offline")
            self.assertEqual(len(seen), 2)

    async def test_live_text_candidates_resolution_and_exclusions(self):
        register_schema(self.db, "mouse", {"sensor_model": Field("传感器型号", "text", aliases=("传感器",))})
        self.add_versions("mouse", [dict(sensor_model=v) for v in
                                   ("星河传感器V2", "Nova Max", "Nova Mini", "晶体Pro", "晶体 PRO")])
        self.add_versions("keyboard", [dict(switch_name=v) for v in
                                       ("暮色轴轻雾版", "清泉轴Pro", "清泉轴", "北辰轴V3")])
        index = AttributeSchemaRetriever(self.db)
        self.assertIn("sensor_model", index.retrieve("mouse", "星河二代", top_k=1))
        requests = []

        def handle(request):
            messages = json.loads(request.content)["messages"]
            requests.append(json.loads(messages[1]["content"])["fields"])
            content = dict(hard_constraints={key: reply}, soft_query_facets=[])
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(content)}}]})

        with patch.dict(os.environ, dict(KEYMIND_MODEL="mock", KEYMIND_API_KEY="fake"), clear=True):
            parser = QueryParser(self.db, live=True, transport=httpx.MockTransport(handle))
            self.addAsyncCleanup(parser.aclose)
            for category, key, query, reply, expected in [
                ("keyboard", "switch_name", "想要暮色轻雾版", "暮色轻雾版", "暮色轴轻雾版"),
                ("keyboard", "switch_name", "清泉 pro", "清泉 PRO", "清泉轴Pro"),
                ("keyboard", "switch_name", "要北辰三代，不要清泉 Pro", "清泉轴Pro", "北辰轴V3"),
                ("mouse", "sensor_model", "要星河二代，别用Nova Max", "Nova Max", "星河传感器V2"),
                ("mouse", "sensor_model", "只要 nova MINI", "nova mini", "Nova Mini"),
                ("mouse", "sensor_model", "不留星河二代", "星河二代", None),
                ("mouse", "sensor_model", "星河二代算了，改用 Nova Mini", "星河二代", "Nova Mini"),
                ("mouse", "sensor_model", "要星河二代，不要未知款", "未知款", "星河传感器V2"),
                ("mouse", "sensor_model", "晶体 PRO", "晶体 PRO", "晶体 PRO"),
            ]:
                with self.subTest(query=query):
                    plan = await parser.parse(query, category)
                    self.assertEqual(plan.parser_mode, "live")
                    self.assertEqual(plan.hard_constraints, {key: expected} if expected else {})
                    candidates = requests[-1][key]["candidate_values"]
                    self.assertLessEqual(len(candidates), 10)
                    if expected:
                        self.assertIn(expected, candidates)
                    self.assertNotIn("sensor_model" if category == "keyboard" else "switch_name", requests[-1])
            reply = "晶体 pro"
            ambiguous = await parser.parse(reply, "mouse")
            self.assertNotIn(ambiguous.hard_constraints.get(key), ["晶体Pro", "晶体 PRO"])
            key, reply = "color_family", "靛青"
            self.assertEqual((await parser.parse(reply, "keyboard")).hard_constraints, {key: reply})
            self.assertEqual((await parser.parse("不要靛青", "keyboard")).hard_constraints, {})

    async def test_live_amount_protocol(self):
        def handle(request):
            content = dict(hard_constraints=hard, soft_query_facets=[])
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(content)}}]})

        with patch.dict(os.environ, dict(KEYMIND_MODEL="mock", KEYMIND_API_KEY="fake"), clear=True):
            parser = QueryParser(self.db, live=True, transport=httpx.MockTransport(handle))
            self.addAsyncCleanup(parser.aclose)
            for hard, mode in [({"price_yuan": {"max": 399.99}}, "live"),
                               ({"price_fen": 400}, "offline"), ({"price_yuan": "400分"}, "offline")]:
                plan = await parser.parse("399.99元以内", "keyboard")
                self.assertEqual(plan.parser_mode, mode)
                self.assertEqual(plan.hard_constraints, {"price_fen": {"max": 39999}})


MODES = ("rule", "bm25", "vector", "hybrid", "hybrid_rerank")


class Vectors:
    model = "offline-v1"

    def __init__(self):
        self.batches = []

    async def encode(self, texts):
        self.batches.append(list(texts))
        return [[1., 3. * ("麻将音" in t), 3. * ("静音红" in t or t == "静音")]
                for t in texts]


class Rank:
    def __init__(self):
        self.calls = []

    async def rank(self, query, documents, top_n):
        self.calls.append((query, documents, top_n))
        return list(reversed(range(top_n)))


def ids(response):
    return [r["version_id"] for r in response.results]


def assert_wireless_order(test, result):
    test.assertFalse(result.degraded, result.degrade_reason)
    test.assertGreaterEqual(result.hard_matched_total, 3)
    test.assertGreater(result.unknown_passed_total, 0)
    test.assertEqual(len(result.results), result.hard_matched_total + result.unknown_passed_total)
    previous_missing, previous_score = 0, float("inf")
    for i, card in enumerate(result.results):
        connection = {row["value_norm_str"] for row in card["matched_evidence"]["attributes"]
                      if row["canonical_key"] == "connectivity"}
        price = card["price_min_fen"]
        if price is not None:
            test.assertLessEqual(price, 50000)
        test.assertLessEqual(connection, {"wireless", "tri_mode", "dual_mode"})
        missing = int(price is None) + int(not connection)
        test.assertEqual(missing == 0, i < result.hard_matched_total, card["version_id"])
        test.assertEqual(card["match_tier"], "lenient_unknown" if missing else "confirmed")
        test.assertGreaterEqual(missing, previous_missing)
        test.assertLessEqual(card["scores"]["final"], previous_score)
        previous_missing, previous_score = missing, card["scores"]["final"]


class JointFeasibilityTests(CatalogCase):
    async def test_pairwise_possible_but_triple_impossible(self):
        for category, yes, no, wanted in [
            ("keyboard", ("是", "是", "250元"), ("否", "否", "450元"),
             dict(has_knob=True, quiet_flag=True, price_fen={"max": 30000})),
            ("mouse", ("26000", "55g", "抓握"), ("8000", "70g", "趴握"),
             dict(dpi_max={"min": 16000}, weight_g={"max": 60}, grip_style="抓握")),
        ]:
            with self.subTest(category=category):
                self.add_versions(category, [
                    {k: (no if i == j else yes)[i] for i, k in enumerate(wanted)}
                    for j in range(3)
                ] + [{}])
                engine = ProductRecallEngine(self.db, joint_feasibility=True)
                self.addAsyncCleanup(engine.aclose)
                for pair in combinations(wanted.items(), 2):
                    result = await engine.recall(QueryPlan("", category, dict(pair)), mode="rule")
                    self.assertEqual(result.hard_matched_total, 1)
                plan = QueryPlan("", category, wanted)
                legacy = await engine.recall(plan, mode="rule", joint_feasibility=False)
                self.assertEqual(ids(legacy), [category + "3"])
                result = await engine.recall(plan, mode="rule")
                self.assertEqual((result.checked, result.rejected_total, ids(result)), (4, 4, []))

    async def test_unmeasured_triple_is_not_a_contradiction(self):
        self.add_versions("mouse", [dict(weight_g="55g", grip_style="抓握"),
                                    dict(dpi_max="26000", grip_style="抓握"),
                                    dict(weight_g="55g", dpi_max="26000")])
        engine = ProductRecallEngine(self.db, joint_feasibility=True)
        self.addAsyncCleanup(engine.aclose)
        result = await engine.recall("至少16000dpi，净重不超60g，抓握", "mouse", mode="rule")
        self.assertEqual((result.checked, result.unknown_passed_total), (3, 3))


class RecallTests(CatalogCase):
    def setUp(self):
        super().setUp()
        self.normalizer = Normalizer(self.db, "keyboard")
        self.vectors, self.ranker = Vectors(), Rank()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cache = Path(self.tmp.name) / "cache.sqlite3"
        noise = dict(category="competitor_or_noise", summary="竞品污染", quote="对手原句", source_id="NO")
        self.ingest("K1", "419", "三模",
                    block("紫薇轴", spec("静音", "否", source="BV紫", sound_impression="麻将音")),
                    block("静音红轴", spec("手感", "柔和", source="BV红", sound_impression="静音")),
                    layout="98%", material="铝合金", classified_segments={"competitor_or_noise": [noise]},
                    pros=[dict(point="竞品污染", quote="对手原句")])
        self.ingest("K2", "359", "三模", block("有线轴", spec("连接", "有线")))
        self.ingest("K3", "500", "无线", layout="75%", material="塑料")
        self.ingest("K4", "299~529", "双模")
        self.ingest("K5", "529", "无线")
        self.ingest("K6", "699", "三模")
        self.ingest("K0", None, None, material="塑料")
        self.ingest("K7", None, None, material="塑料")
        self.db.execute("UPDATE product_models SET data_tier='verified_v09' WHERE model_id='K7'")
        self.ingest("K8", "999", "三模", block("", spec("单模版首发价", "199", "元")))

    def ingest(self, key, price, connection, *variants, layout=None, material=None, **extra):
        shared = {k: [spec(k, v)] for k, v in [
            ("价格", price), ("连接方式", connection), ("配列", layout), ("外壳材质", material)
        ] if v is not None}
        data = dict(product(*variants, shared_specs=shared, **extra), product_id=key, model=key)
        ingest_product(self.db, data, self.normalizer, "2026-12-27")

    def engine(self, **options):
        defaults = dict(encoder=self.vectors, reranker=self.ranker, cache_path=self.cache)
        engine = ProductRecallEngine(self.db, **(defaults | options))
        self.addAsyncCleanup(engine.aclose)
        return engine

    async def test_identical_plan_all_modes_and_full_counts_before_top_k(self):
        plan = QueryPlan("500以内无线，麻将音", "keyboard",
                         {"price_max_fen": 50000, "connectivity": "wireless"}, ["麻将音"])
        engine = self.engine()
        for mode in MODES:
            with self.subTest(mode=mode):
                result = await engine.recall(plan, mode=mode, top_k=50)
                self.assertIs(result.query_plan, plan)
                self.assertEqual(result.mode, mode)
                self.assertFalse(result.degraded, result.degrade_reason)
                self.assertGreaterEqual(result.latency_ms, 0)
                self.assertEqual((result.checked, result.hard_matched_total, result.unknown_passed_total,
                                  result.rejected_total), (10, 4, 2, 4))
                self.assertCountEqual([r["model_id"] for r in result.results], ["K1", "K1", "K3", "K4", "K0", "K8"])
                self.assertEqual(len(set(ids(result))), 6)
                json.dumps(asdict(result), allow_nan=False)
                for card in result.results:
                    self.assertTrue({"version_id", "model_id", "category", "brand", "model_name", "variant_label",
                                     "switch_name_norm", "price_min_fen", "price_max_fen", "price_basis",
                                     "unknown_warnings", "scores", "matched_evidence"} <= card.keys())
                    self.assertLessEqual(card["price_min_fen"] or 0, 50000)
                    self.assertTrue(any(card["price_basis"] in w for w in card["unknown_warnings"]))
                    scores = card["scores"]
                    self.assertEqual(set(scores), {"bm25", "vector", "rrf", "rerank", "final"})
                    self.assertEqual(scores["bm25"] is not None, mode in ("bm25", "hybrid", "hybrid_rerank"))
                    self.assertEqual(scores["vector"] is not None, mode in ("vector", "hybrid", "hybrid_rerank"))
                    self.assertEqual(scores["rrf"] is not None, mode.startswith("hybrid"))
                    self.assertEqual(scores["rerank"] is not None, mode == "hybrid_rerank")
                finals = [r["scores"]["final"] for r in result.results]
                self.assertEqual(finals, sorted(finals, reverse=True))
        self.assertEqual(self.ranker.calls[0][0], "麻将音")
        for doc in self.ranker.calls[0][1]:
            self.assertNotRegex(doc, "竞品污染|对手原句|有线轴|keyboard 示例 K[567] ")
        for batch in self.vectors.batches:
            self.assertNotRegex(" ".join(batch), "有线轴|keyboard 示例 K[567] ")
        limited = await engine.recall("500以内，无线", "keyboard", mode="rule", top_k=1)
        self.assertEqual((limited.checked, limited.hard_matched_total, len(limited.results)), (10, 4, 1))

    async def test_unknowns_annotated_penalized_and_strictly_isolated(self):
        class Ties:
            async def encode(self, texts):
                return [[1.0] for _ in texts]

            async def rank(self, query, documents, top_n):
                return list(range(top_n))

        engine = self.engine(encoder=Ties(), reranker=Ties())
        plan = QueryPlan("无关词", "keyboard", {"price_fen": {"max": 50000}, "connectivity": "wireless"})
        for mode in MODES:
            with self.subTest(mode=mode):
                result = await engine.recall(plan, mode=mode)
                self.assertEqual([r["model_id"] for r in result.results[-2:]], ["K8", "K0"])
                for card in result.results:
                    warnings = " ".join(card["unknown_warnings"])
                    self.assertEqual("connectivity" in warnings, card["model_id"] in ("K0", "K8"))
                    self.assertEqual("price_fen" in warnings, card["model_id"] == "K0")
                    if card["model_id"] == "K8":
                        self.assertNotIn("tri_mode", str(card["matched_evidence"]))
        strict = await engine.recall(plan, mode="rule", lenient_unknown_pass=False)
        self.assertEqual((strict.unknown_passed_total, strict.rejected_total), (0, 6))
        self.assertCountEqual([r["model_id"] for r in strict.results], ["K1", "K1", "K3", "K4"])

    async def test_higher_unknown_scores_cannot_cross_tiers_or_missing_counts(self):
        class StrongUnknown:
            async def encode(self, texts):
                return [[1., 0.] if t == "麻将音" or "高分轴" in t else [0., 1.] for t in texts]

        self.ingest("STRONG", None, None,
                    block("高分轴", spec("手感", "扎实", sound_impression="麻将音 " * 30)))
        engine = self.engine(encoder=StrongUnknown())
        orders = {}
        for mode in MODES:
            with self.subTest(mode=mode):
                result = await engine.recall(WIRELESS_QUERY, "keyboard", mode=mode, top_k=50)
                orders[mode] = ids(result)
                assert_wireless_order(self, result)
                self.assertEqual(result.results[4]["model_id"], "K8")
                if mode in ("bm25", "vector"):
                    strong = next(c for c in result.results if c["model_id"] == "STRONG")
                    self.assertGreater(strong["scores"][mode], result.results[0]["scores"][mode])
                    self.assertEqual(result.results[-2]["model_id"], "STRONG")
        # 重排器完全逆序，但只能改变相同缺失数的卡片之间的次序。
        hybrid = orders["hybrid"]
        self.assertEqual(orders["hybrid_rerank"], hybrid[:4][::-1] + hybrid[4:5] + hybrid[-2:][::-1])

    async def test_unfeasible_budget_or_enum_blocks_unknowns_before_scoring(self):
        self.ingest("UNPRICED", None, "三模", block("静音轴", spec("静音", "是")), material="铝合金")
        engine = self.engine()
        for query in [INFEASIBLE_QUERY, QueryPlan("预算", "keyboard", {"price_max_fen": 5000}),
                      QueryPlan("木质", "keyboard", {"case_material": "wood"})]:
            with self.subTest(query=query):
                result = await engine.recall(query, "keyboard", mode="hybrid_rerank")
                self.assertEqual((result.checked, result.hard_matched_total, result.unknown_passed_total,
                                  result.rejected_total, len(result.results)), (11, 0, 0, 11, 0))
        self.assertFalse(self.vectors.batches or self.ranker.calls)

    async def test_feasibility_is_per_field_across_whole_category(self):
        engine = self.engine()
        for hard, expected in [
            # 只有 K8 证明预算可行，其他超预算版本证明无线可行，全品类都没有重量证据。
            (dict(price_max_fen=20000, connectivity="wireless", weight_g={"max": 500}), ["K8", "K0"]),
            # K1 的铝壳证据仍需计入全库，尽管它不满足纯有线。
            (dict(connectivity="wired_only", case_material="aluminum"), ["K2", "K8"]),
        ]:
            for constraints in (hard, dict(reversed(hard.items()))):
                result = await engine.recall(QueryPlan("条件", "keyboard", constraints), mode="rule")
                self.assertEqual([c["model_id"] for c in result.results], expected)
                self.assertEqual((result.hard_matched_total, result.unknown_passed_total), (0, len(expected)))

    async def test_shadowed_shared_value_is_not_a_catalog_witness(self):
        self.ingest("OVERRIDE", "399", "三模", block("甲轴", spec("配列", "75%")), layout="65%")
        result = await self.engine().recall(QueryPlan("配列", "keyboard", {"layout_pct": 65}), mode="rule")
        self.assertEqual((result.checked, result.rejected_total, result.results), (11, 11, []))

    async def test_price_overlap_boolean_exact_set_and_rejection(self):
        engine = self.engine(lenient_unknown_pass=False)
        for constraints, expected in [
            ({"price_min_fen": 52900, "price_max_fen": 52900}, ["K4", "K5"]),
            ({"price_fen": {"min": 53000, "max": 69900}}, ["K6"]),
            ({"connectivity": "wired_only"}, ["K2"]),
            ({"connectivity": ["dual_mode", "tri_mode"]}, ["K1", "K1", "K4", "K6"]),
            ({"has_numpad": False, "layout_pct": 75, "case_material": {"plastic", "pc"}}, ["K3"]),
            ({"has_numpad": True, "layout_pct": 98, "case_material": "aluminum", "quiet_flag": True}, ["K1"]),
            ({"price_max_fen": 19899}, []),
        ]:
            with self.subTest(constraints=constraints):
                plan = QueryPlan("条件", "keyboard", constraints)
                result = await engine.recall(plan, mode="rule")
                self.assertCountEqual([r["model_id"] for r in result.results], expected)
                self.assertEqual(result.rejected_total, 10 - len(expected))
        result = await engine.recall("500以内，必须无线，静音轴，铝合金外壳，98%，有数字区",
                                     "keyboard", mode="rule")
        self.assertEqual([r["switch_name_norm"] for r in result.results], ["静音红轴"])
        empty = await engine.recall("不超100", "keyboard", mode="hybrid_rerank")
        self.assertFalse(empty.results)
        self.assertFalse(self.vectors.batches or self.ranker.calls)

    async def test_conflicting_rows_require_a_single_effective_witness(self):
        self.ingest("LAST", "450", "三模",
                    block("轴", spec("连接", "有线"), spec("连接", "双模", source="BV2"),
                          spec("电池", "4000mAh"), spec("电池", "8000mAh", source="BV2")))
        engine = self.engine(lenient_unknown_pass=False)
        for mode, low, high, count in [("wireless", 7000, 9000, 1), ("tri_mode", 7000, 9000, 0),
                                       ("wireless", 5000, 6000, 0)]:
            plan = QueryPlan("条件", "keyboard", dict(connectivity=mode, battery_mah={"min": low, "max": high}))
            result = await engine.recall(plan, mode="rule", top_k=1)
            self.assertEqual((result.checked, len(result.results)), (11, count))
            if count:
                attributes = result.results[0]["matched_evidence"]["attributes"]
                self.assertEqual({r["canonical_key"] for r in attributes}, {"battery_mah", "connectivity"})
                self.assertEqual({r["source_bvid"] for r in attributes}, {"BV2"})

    async def test_impossible_constraints_cannot_pass_even_on_missing_fields(self):
        engine = self.engine()
        for hard in [dict(price_max_fen=30000, price_min_fen=50000),
                     dict(weight_g={"min": 500, "max": 300}), dict(connectivity=[])]:
            with self.subTest(hard=hard):
                result = await engine.recall(QueryPlan("冲突", "keyboard", hard), mode="hybrid")
                self.assertEqual((result.checked, result.rejected_total, result.results), (10, 10, []))
        self.assertFalse(self.vectors.batches)

    async def test_plan_and_mode_guardrails(self):
        engine = self.engine()
        with self.assertRaises(ValueError):
            await engine.recall(QueryPlan("金额", "keyboard", {"price_max_fen": 39.5}))
        with self.assertRaises(ValueError):
            await engine.recall(QueryPlan("类别", "mouse"), "keyboard")
        with self.assertRaises(ValueError):
            await engine.recall("查询", "keyboard", mode="unknown")
        self.assertFalse(self.vectors.batches or self.ranker.calls)

    async def test_open_ended_and_discrete_evidence(self):
        self.ingest("OPEN", None, "无线", block("甲", spec("价格", "199元起"),
                    spec("价格", "399元", source="BV2"), spec("电池容量", "4000mAh起")))
        self.ingest("GAP", None, "无线", block("乙", spec("价格", "199元"), spec("价格", "499元")))
        engine = self.engine()
        plan = QueryPlan("预算", "keyboard", dict(price_fen={"min": 30000, "max": 40000}))
        strict = await engine.recall(plan, mode="rule", lenient_unknown_pass=False)
        self.assertCountEqual([r["model_id"] for r in strict.results], ["K2", "K4", "OPEN"])
        card = next(r for r in strict.results if r["model_id"] == "OPEN")
        self.assertEqual([r["source_bvid"] for r in card["matched_evidence"]["attributes"]], ["BV2"])
        plan = QueryPlan("电池", "keyboard", dict(battery_mah={"min": 5000}))
        result = await engine.recall(plan, mode="rule", top_k=50)
        card = next(r for r in result.results if r["model_id"] == "OPEN")
        self.assertIn("battery_mah", str(card["unknown_warnings"]))

    async def test_rrf_opposing_ranks_prefer_confirmed_version_on_tie(self):
        class Opposing:
            async def encode(self, texts):
                return [[-1., 0.] if "LAST" in t else [1., float("K0" in t and "keyboard" in t)]
                        for t in texts]

        # 词法偏向 K0，向量偏向已确认连接方式的 K3，第三张卡在两路中均排末位。
        self.ingest("LAST", "200", "无线", material="塑料")
        self.db.execute("UPDATE product_models SET data_tier='verified_v09' WHERE model_id NOT IN ('K0','K3')")
        engine = self.engine(encoder=Opposing())
        plan = QueryPlan("K0", "keyboard", dict(case_material="plastic", connectivity="wireless"))
        for mode in ("bm25", "vector", "hybrid"):
            result = await engine.recall(plan, mode=mode)
            self.assertEqual(len(result.results), 3)
            self.assertFalse(result.degraded)
            self.assertEqual([c["model_id"] for c in result.results], ["K3", "LAST", "K0"], mode)
            if mode != "vector":
                self.assertGreater(result.results[-1]["scores"]["bm25"], result.results[0]["scores"]["bm25"])

    async def test_independent_variants_and_traceable_narratives(self):
        engine = self.engine(lenient_unknown_pass=False)
        for mode in ("bm25", "vector", "hybrid"):
            for phrase, switch in [("麻将音", "紫薇轴"), ("静音", "静音红轴")]:
                with self.subTest(mode=mode, phrase=phrase):
                    plan = QueryPlan(phrase, "keyboard", {"layout_pct": 98}, [phrase])
                    result = await engine.recall(plan, mode=mode)
                    self.assertEqual(len(set(ids(result))), 2)
                    self.assertEqual(result.results[0]["switch_name_norm"], switch)
                    for card in result.results:
                        evidence = card["matched_evidence"]
                        violet = card["switch_name_norm"] == "紫薇轴"
                        self.assertNotRegex(str(evidence), "竞品污染|对手原句|competitor_or_noise")
                        for row in evidence["narratives"]:
                            self.assertEqual(row["source_bvid"], "BV紫" if violet else "BV红")
                            self.assertEqual(row["text"], "麻将音" if violet else "静音")
                    first = result.results[0]["matched_evidence"]["narratives"][0]
                    self.assertEqual((first["facet"], first["text"], first["source_ts"]),
                                     ("sound_impression", phrase, "1.25-3"))
                    self.assertTrue(first["quote"])


    def add_mice(self, include_unknown=False):
        normalizer = Normalizer(self.db, "mouse")
        model = dict(model_id="M", category="mouse", brand="示例", model_name="鼠标", aliases=[],
                     data_tier="experimental_v3", source_video_count=1, updated_at="2026")
        save_model(self.db, model)
        for i, values in enumerate([("26000", "0.055kg", "抓握"), ("8000", "55g", "抓握"),
                                    ("26000", "70g", "抓握"), ("26000", "55g", "趴握")]):
            rows = [dict(normalizer.attribute(k, v), source_bvid="BV1", source_quote=v,
                         source_ts="0-1", inherited_from_model=0)
                    for k, v in zip(MOUSE, values, strict=True)]
            save_version(self.db, model, normalizer.fields, version_id=f"M{i}", label=str(i),
                         attributes=rows, narratives=[], clips=[], raw_keys=[])
        if include_unknown:
            save_version(self.db, model, normalizer.fields, version_id="M4", label="未知",
                         attributes=[], narratives=[], clips=[], raw_keys=[])

    async def test_mouse_unfeasible_dpi_rejects_even_unmeasured_version(self):
        self.add_mice(include_unknown=True)
        engine = self.engine()
        result = await engine.recall("至少999999dpi", "mouse", mode="hybrid")
        self.assertEqual(result.query_plan.hard_constraints, {"dpi_max": {"min": 999999}})
        self.assertEqual((result.checked, result.hard_matched_total, result.unknown_passed_total,
                          result.rejected_total, len(result.results)), (5, 0, 0, 5, 0))
        self.assertFalse(self.vectors.batches)
        allowed = await engine.recall("至少16000dpi", "mouse", mode="rule")
        self.assertEqual(ids(allowed), ["M0", "M2", "M3", "M4"])

    async def test_mouse_schema_filters_each_dimension_without_adapter(self):
        self.add_mice()
        engine = self.engine()
        self.assertEqual((await engine.recall("无线", "keyboard", mode="rule")).checked, 10)
        result = await engine.recall("至少16000dpi，净重不超60g，抓握", "mouse", mode="hybrid")
        self.assertEqual((result.checked, result.rejected_total, ids(result)), (4, 3, ["M0"]))
        self.assertFalse(result.degraded)
        self.assertEqual(result.results[0]["category"], "mouse")

    async def test_vector_failure_or_timeout_preserves_bm25_pool_and_order(self):
        class Broken:
            async def encode(self, texts):
                if timeout:
                    await asyncio.sleep(5)
                raise RuntimeError("secret")

        baseline = await self.engine().recall("500以内，无线，麻将音", "keyboard", mode="bm25")
        for timeout in (True, False):
            for mode in ("vector", "hybrid", "hybrid_rerank"):
                with self.subTest(mode=mode, timeout=timeout):
                    engine = self.engine(encoder=Broken(), vector_timeout=0.02)
                    result = await engine.recall(baseline.query_plan, mode=mode)
                    self.assertTrue(result.degraded)
                    self.assertIn("vector", result.degrade_reason)
                    self.assertNotIn("secret", result.degrade_reason)
                    self.assertEqual(result.results, baseline.results)
                    self.assertEqual(result.checked, 10)
        self.assertFalse(self.ranker.calls)

    async def test_rerank_timeout_error_and_silent_provider_fallback(self):
        class Broken:
            async def rank(self, query, documents, top_n):
                if timeout:
                    await asyncio.sleep(5)
                raise RuntimeError("secret")

        baseline = await self.engine().recall("500以内，麻将音", "keyboard", mode="hybrid")
        for timeout in (True, False):
            engine = self.engine(reranker=Broken(), rerank_timeout=0.02)
            result = await engine.recall(baseline.query_plan, mode="hybrid_rerank")
            self.assertTrue(result.degraded)
            self.assertIn("rerank", result.degrade_reason)
            self.assertNotIn("secret", result.degrade_reason)
            self.assertEqual(result.results, baseline.results)

        def identity(request):
            n = json.loads(request.content)["top_n"]
            return httpx.Response(200, json={"results": [{"index": i} for i in range(n)]})

        for handler, degraded in [(lambda r: httpx.Response(503), True), (identity, False)]:
            provider = Reranker("https://example.invalid", "mock", transport=httpx.MockTransport(handler))
            self.addAsyncCleanup(provider.aclose)
            result = await self.engine(reranker=provider).recall(baseline.query_plan, mode="hybrid_rerank")
            self.assertEqual(ids(result), ids(baseline))
            self.assertEqual(result.degraded, degraded)

    async def test_rerank_only_top_twenty_before_output_limit(self):
        for i in range(25):
            self.ingest(f"EX{i}", "499", "无线")
        engine = self.engine()
        base = await engine.recall("500以内，无线，麻将音", "keyboard", mode="hybrid", top_k=50)
        expected = ids(base)[19::-1] + ids(base)[20:]
        for k in (3, 50):
            result = await engine.recall(base.query_plan, mode="hybrid_rerank", top_k=k)
            self.assertEqual(ids(result), expected[:k])
            self.assertEqual((len(self.ranker.calls[-1][1]), self.ranker.calls[-1][2]), (20, 20))
            self.assertTrue(all("keyboard 示例 K0 " not in doc and "keyboard 示例 K8 " not in doc
                                for doc in self.ranker.calls[-1][1]))
            self.assertTrue(all(c["match_tier"] == "confirmed" for c in result.results[:20]))
            self.assertFalse(result.degraded)

    async def test_partial_warmup_survives_second_chunk_failure(self):
        class Interrupted(Vectors):
            async def encode(self, texts):
                vectors = await super().encode(texts)
                if len(self.batches) == 2:
                    raise httpx.ReadTimeout("mock")
                return vectors

        for i in range(15):
            self.ingest(f"EX{i}", "399", "无线")
        encoder = Interrupted()
        plan = QueryPlan("仅查询", "keyboard")
        result = await self.engine(encoder=encoder).recall(plan, mode="vector")
        self.assertEqual(result.degrade_reason, "vector_ReadTimeout -> bm25")
        with sqlite3.connect(self.cache) as db:
            self.addCleanup(db.close)
            self.assertEqual(db.execute("SELECT count(*) FROM embeddings").fetchone()[0], 20)
        retried = await self.engine(encoder=encoder).recall(plan, mode="vector")
        self.assertFalse(retried.degraded)
        self.assertEqual([len(b) for b in encoder.batches], [20, 5, 5, 1])
        self.assertEqual(encoder.batches[1], encoder.batches[2])
        self.assertTrue(set(encoder.batches[0]).isdisjoint(encoder.batches[2]))
        self.assertNotIn(plan.raw_query.encode(), self.cache.read_bytes())

    async def test_persistent_cache_by_model_and_hash_queries_never_persist(self):
        plan = QueryPlan("仅查询用词", "keyboard")
        for i in range(2):
            result = await self.engine().recall(plan, mode="vector")
            self.assertFalse(result.degraded)
            self.assertTrue(self.cache.is_file())
        self.assertEqual([len(b) for b in self.vectors.batches], [10, 1, 1])
        self.assertNotIn(plan.raw_query.encode(), self.cache.read_bytes())
        self.ingest("EX", "499", "三模")
        await self.engine().recall(plan, mode="vector", top_k=1)
        self.assertEqual([len(b) for b in self.vectors.batches], [10, 1, 1, 1, 1])
        self.assertIn("keyboard 示例 EX", self.vectors.batches[-2][0])
        self.vectors.model = "offline-v2"
        await self.engine().recall(plan, mode="vector")
        self.assertEqual(len(self.vectors.batches[-2]), 11)

    async def test_shared_embedding_client_cosine_and_model_selection(self):
        calls = []

        def handle(request):
            body = json.loads(request.content)
            calls.append(body["model"])
            return httpx.Response(200, json={"data": [
                {"index": i, "embedding": [1., 0.] if text == "找" or "紫薇" in text else [50., 50.]}
                for i, text in reversed(list(enumerate(body["input"])))
            ]})

        client = Embeddings("https://example.invalid", "mock", "mock", httpx.MockTransport(handle))
        self.addAsyncCleanup(client.aclose)
        result = await self.engine(encoder=client).recall("找", "keyboard", mode="vector")
        self.assertEqual(result.results[0]["switch_name_norm"], "紫薇轴")
        self.assertAlmostEqual(result.results[1]["scores"]["vector"], 2 ** -0.5)
        self.assertEqual(calls, ["mock", "mock"])

    async def test_compact_rerank_doc_is_category_agnostic_bounded_and_deduplicated(self):
        structured = (
            "mouse 示例 轻量化无线鼠标 白色版\n"
            "最高分辨率 (dpi_max): 26000dpi\n"
            "重量 (weight_g): 52g\n"
            "握法 (grip_style): 抓握"
        )
        filler = "\n".join(f"补充参数{i}: 常规数值{i}，细节描述文本重复占用空间" for i in range(120))
        longtail = (
            filler
            + "\n[pros]\n微动清脆跟手，趴握抓握都稳\n微动清脆跟手，趴握抓握都稳\n"
            + "[competitor_or_noise]\n竞品毒蝰外壳更滑不推荐\n"
            + "[battery]\n满电连续办公可用两周不断联\n"
        )
        compact = compact_rerank_doc(structured, longtail, "微动清脆 续航", max_chars=500)
        self.assertLessEqual(len(compact), 500)
        self.assertTrue(compact.startswith("mouse 示例 轻量化无线鼠标 白色版"))
        self.assertIn("52g", compact)
        self.assertIn("微动清脆跟手", compact)
        self.assertEqual(compact.count("微动清脆跟手"), 1)
        self.assertNotIn("竞品毒蝰", compact)

    async def test_configurable_rerank_window_and_compact_payload(self):
        for i in range(15):
            long_quote = "重复评测长段描述" * 200
            self.ingest(
                f"BIG{i}", "399", "无线",
                block("甲", spec("价格", "399元"), spec("连接方式", "无线"),
                      spec("长尾备注", f"清脆麻将音 {long_quote}")),
            )
        engine = self.engine(rerank_top_k=10, rerank_max_chars=500)
        result = await engine.recall("500以内，无线，麻将音", "keyboard", mode="hybrid_rerank", top_k=10)
        self.assertFalse(result.degraded)
        self.assertEqual(len(self.ranker.calls[-1][1]), 10)
        self.assertEqual(self.ranker.calls[-1][2], 10)
        self.assertTrue(all(len(doc) <= 500 for doc in self.ranker.calls[-1][1]))
        with self.assertRaises(ValueError):
            self.engine(rerank_top_k=0)
        with self.assertRaises(ValueError):
            self.engine(rerank_max_chars=-1)

    async def test_bm25_caches_doc_tokens_without_changing_scores(self):
        from backend.experimental_v3 import recall as recall_mod

        engine = self.engine()
        plan = QueryPlan("500以内，无线，麻将音", "keyboard", {"price_fen": {"max": 50000}}, ["麻将音"])
        first = engine.recall_sync(plan, mode="bm25", top_k=10)
        calls = []
        orig = recall_mod.tokens

        def spy(text):
            calls.append(text)
            return orig(text)

        with patch.object(recall_mod, "tokens", side_effect=spy):
            second = engine.recall_sync(plan, mode="bm25", top_k=10)
        self.assertEqual([r["version_id"] for r in first.results], [r["version_id"] for r in second.results])
        self.assertEqual([r["scores"]["bm25"] for r in first.results], [r["scores"]["bm25"] for r in second.results])
        # 第二次仅对查询词及解释摘录分词，不再对完整搜索文档分词。
        self.assertFalse(any("keyboard 示例" in text for text in calls))


CATALOG = Path(__file__).resolve().parents[1] / ".local/experimental_v3/catalog_v3.db"


@unittest.skipUnless(CATALOG.is_file(), "本机没有 Stage 1 快照")
class RealCatalogTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_wireless_order_all_semantic_modes(self):
        engine = ProductRecallEngine(CATALOG, encoder=Vectors(), reranker=Rank(), cache_path=None)
        self.addAsyncCleanup(engine.aclose)
        total, = engine.db.execute("SELECT count(*) FROM product_versions WHERE category='keyboard'").fetchone()
        for mode in ("bm25", "vector", "hybrid", "hybrid_rerank"):
            with self.subTest(mode=mode):
                result = await engine.recall(WIRELESS_QUERY, "keyboard", mode=mode, top_k=total)
                assert_wireless_order(self, result)

    async def test_real_budget_with_zero_known_matches_rejects_whole_category(self):
        encoder = Vectors()
        engine = ProductRecallEngine(CATALOG, encoder=encoder, cache_path=None)
        self.addAsyncCleanup(engine.aclose)
        total, priced, affordable = engine.db.execute("""
            SELECT count(*),count(price_min_fen),sum(price_min_fen<=5000)
            FROM product_versions WHERE category='keyboard'""").fetchone()
        self.assertGreater(priced, 0)
        self.assertLess(priced, total)
        self.assertEqual(affordable, 0)
        for mode in MODES:
            with self.subTest(mode=mode):
                result = await engine.recall(INFEASIBLE_QUERY, "keyboard", mode=mode)
                self.assertEqual((result.checked, result.hard_matched_total, result.unknown_passed_total,
                                  result.rejected_total, len(result.results)), (total, 0, 0, total, 0))
        self.assertFalse(encoder.batches)

    async def test_real_offline_full_pool_witnesses(self):
        engine = ProductRecallEngine(CATALOG)
        self.addAsyncCleanup(engine.aclose)
        db = sqlite3.connect(CATALOG.as_uri() + "?mode=ro", uri=True)
        self.addCleanup(db.close)
        total, = db.execute("SELECT count(*) FROM product_versions WHERE category='keyboard'").fetchone()
        result = await engine.recall("500以内，必须无线", "keyboard", mode="rule", top_k=total)
        self.assertEqual(result.checked, total)
        self.assertEqual(result.hard_matched_total + result.unknown_passed_total, len(result.results))
        self.assertEqual(result.rejected_total + len(result.results), total)
        self.assertGreater(result.unknown_passed_total, 0)
        self.assertGreater(result.hard_matched_total, 0)
        unknown = 0
        for card in result.results:
            key = card["version_id"]
            price, missing = db.execute("""SELECT price_min_fen,unknown_core_fields_json
                FROM product_versions WHERE version_id=?""", (key,)).fetchone()
            self.assertTrue(price is None or price <= 50000, key)
            warnings = " ".join(card["unknown_warnings"])
            self.assertEqual("price_fen" in warnings, price is None, key)
            rows = db.execute("""SELECT inherited_from_model,value_norm_str FROM version_attributes
                WHERE version_id=? AND canonical_key='connectivity'""", (key,)).fetchall()
            values = {v for inherited, v in rows if not inherited} or {v for _, v in rows}
            if "connectivity" in json.loads(missing):
                values.clear()
            self.assertEqual("connectivity" in warnings, not values, key)
            if values:
                self.assertTrue(values & {"wireless", "dual_mode", "tri_mode"}, key)
            unknown += int(not values or price is None)
        self.assertEqual(unknown, result.unknown_passed_total)


if __name__ == "__main__":
    unittest.main()
