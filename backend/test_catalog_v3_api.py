"""主站 V3 目录的离线回归。台账、照片、影棚图和同版录音全部在临时目录内生成。"""

import asyncio
import hashlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
import wave
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from PIL import Image

from backend.domain.catalog import SearchCriteria, Version
from backend.experimental_v3 import media_manifest as manifest
from backend.experimental_v3.media_appearance import make_appearance
from backend.experimental_v3.normalize import Normalizer
from backend.experimental_v3.recall import ProductRecallEngine, QueryPlan
from backend.experimental_v3.schema import KEYBOARD_SCHEMA, create_schema, register_schema
from backend.experimental_v3.store import save_model, save_version
from backend.infrastructure.catalog_v3_adapter import CatalogV3UseCase
from backend.infrastructure.knowledge import Knowledge
from backend.infrastructure.semantic_preview import SemanticPreviewer
from backend.presentation.api import create


MEDIA = "/api/v1/media/v3"
BROWSE = "/api/v1/catalog/browse"
LOOKUP = "/api/v1/knowledge/lookup"
REQUEST = dict(requestId="预览", category="keyboard")
FILTERS = dict(switchType="linear", caseMaterial="aluminum", mountStructure="gasket",
               connectivity="tri_mode", hasKnob=True, hasScreen=False)


def ids(result):
    return [item["versionId"] for item in result["items"]]


def recording(sample):
    data = io.BytesIO()
    with wave.open(data, "wb") as stream:
        stream.setparams((1, 2, 8000, 0, "NONE", "无压缩"))
        stream.writeframes(sample * 8000)
    return data.getvalue()


def save_media(folder, content, extension):
    folder.mkdir(parents=True, exist_ok=True)
    sha = hashlib.sha256(content).hexdigest()
    (folder / f"{sha}.{extension}").write_bytes(content)
    return sha


def photo(folder, color):
    data = io.BytesIO()
    Image.new("RGB", (64, 24), color).save(data, "WEBP")
    return save_media(folder, data.getvalue(), "webp")


class CatalogCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.db = self.root / "catalog_v3.db"
        self.media = self.root / "media"
        self.audio = self.root / "derived"
        self.audio.mkdir()
        self.enterContext(patch.dict(os.environ, KEYMIND_AUDIO_V3_ROOT=str(self.audio), KEYMIND_SNAPSHOT_DIR=""))
        self.wav = recording(b"\x01\x00")
        (self.audio / "typing.wav").write_bytes(self.wav)
        (self.audio / "private").write_bytes(b"private")
        (self.root / "outside.wav").write_bytes(self.wav)
        self.packed = recording(b"\x02\x00")
        self.audio_sha = save_media(self.media / "audio", self.packed, "wav")
        self.photo_sha = photo(self.media / "photos", "#fdf1ed")
        self.studio_sha = photo(self.media / "studio", "#eeeeee")
        self.appearance = dict(make_appearance({"has_knob": True}, "粉色", "K75"),
                               case_color="#aabbcc", manual_override=True)
        entries = {}
        for color in ("粉色", manifest.DEFAULT_COLOR):
            entry = manifest.new_entry("M1", "示例", "示例 K75", color, self.appearance)
            entry["selected_photo_sha"] = self.photo_sha
            if color == "粉色":
                entry["studio_render_sha"] = self.studio_sha
            entries[entry["entry_key"]] = entry
        manifest.save_manifest(self.media, {"entries": entries})
        with closing(sqlite3.connect(self.db)) as db:
            self.make_catalog(db)
            db.commit()
        self.catalog = CatalogV3UseCase(self.db, media_dir=self.media, audio_root=self.audio)

    def make_catalog(self, db):
        create_schema(db)
        register_schema(db, "keyboard", KEYBOARD_SCHEMA)
        normalizer = Normalizer(db, "keyboard")
        model = dict(model_id="M1", brand="示例", model_name="示例 K75", category="keyboard",
                     aliases=[], data_tier="experimental_v3", source_video_count=1, updated_at="2026")
        save_model(db, model)
        source = dict(source_bvid="BV1", source_ts="2-3", inherited_from_model=0)

        def add(key, label, attributes, clips=(), tail=(), sound=None):
            rows = [dict(normalizer.attribute(k, v), source_quote=v, **source)
                    for k, v in [*attributes.items(), *tail]]
            narratives = [dict(facet=facet, text=text, quote="原话" + text, **source)
                          for facet, text in (("sound_impression", sound), ("pros", "做工扎实"),
                                              ("cons", "略重")) if text]
            save_version(db, model, normalizer.fields, version_id=key, label=label, attributes=rows,
                         switch_name_norm=attributes.get("轴体名称"), narratives=narratives,
                         raw_keys=[], clips=clips)

        clip = dict(source_id="BV1", start_sec=2, end_sec=3, duration_sec=1)
        # K01 和 K02 同型号同色、不同轴。只能共享照片，不能共享实录。
        add("K01", "静音红轴", {
            "价格": "299元", "配列": "75%", "数字区": "无", "旋钮": "有", "屏幕": "无",
            "配色": "粉色", "连接": "三模", "外壳": "铝合金", "结构": "Gasket", "静音": "是",
            "轴体类型": "线性", "轴体名称": "静音红轴", "重量": "900g", "电池": "4000mAh",
        }, [dict(clip, path="typing.wav", attributed_switch="静音红")], sound="轻柔")
        other = {"配列": "98%", "数字区": "有", "旋钮": "无", "屏幕": "有", "配色": "黑色",
                 "连接": "有线", "外壳": "塑料", "结构": "top", "轴体类型": "段落", "静音": "否"}
        add("K02", "茶轴", {**other, "价格": "199元", "配色": "粉色", "轴体名称": "茶轴",
                            "重量": "900g", "前高": "18mm"},
            [dict(clip, path=path) for path in ("missing.wav", "private", "../outside.wav",
                                                str(self.root / "outside.wav"), ".")])
        add("K03", "极夜白 · 青轴", {**other, "价格": "399元", "配色": "白色", "轴体名称": "青轴",
                                  "连接": "双模", "配列": "87%", "数字区": "无", "前高": "18mm",
                                  "电池": "4000mAh", "回报率": "1000Hz"},
            [dict(clip, path="unpacked.wav", sha256=self.audio_sha)],
            [("灯效", "彩虹灯条")] * 2 + [(f"特色{i}", str(i)) for i in range(65)], "麻将音")
        model = dict(model, model_id="M2", model_name="K98")
        save_model(db, model)
        add("K04", "待补参数", {"配色": "黑色"})
        for i in range(5, 15):
            add(f"K{i:02}", f"版本{i}", {**other, "价格": f"{500 + i}元"})

    def browse(self, page=1, query="", **criteria):
        return self.catalog.browse("keyboard", SearchCriteria(**criteria), page, query)

    def client(self, **options):
        app = create(self.catalog, None, None, None, None, self.root / "dist",
                     media_v3_dir=self.media, **options)
        return self.enterContext(TestClient(app))


class CatalogTests(CatalogCase):
    def test_has_audio_filters_valid_versions_before_pagination(self):
        client = self.client()
        for flag, total in [(None, 14), (False, 14), (True, 2)]:
            result = client.post(BROWSE, json=dict(REQUEST, criteria={"hasAudio": flag})).json()
            self.assertEqual(result["total"], total)
        self.assertEqual(ids(result), ["K01", "K03"])
        self.assertEqual(ids(self.browse(hasAudio=True, maxFen=30000)), ["K01"])
        self.assertEqual(ids(self.browse(hasAudio=True, query="K02")), [])
        (self.audio / "typing.wav").unlink()
        self.assertEqual(ids(self.browse(hasAudio=True)), ["K03"])

    def test_read_only_flat_pagination(self):
        before = self.db.read_bytes()
        first, second = self.browse(), self.browse(page=2)
        self.assertEqual((first["status"], first["categoryStatus"]), ("ok", "ready"))
        self.assertEqual(first["catalogRevision"], self.catalog.revision)
        self.assertEqual([first[k] for k in ("total", "catalogSize", "checked")], [14] * 3)
        self.assertEqual((len(ids(first)), len(ids(second))), (12, 2))
        self.assertCountEqual(ids(first) + ids(second), [f"K{i:02}" for i in range(1, 15)])
        self.assertFalse(self.browse(page=3)["items"])
        self.assertTrue(all(not r["unknownWarnings"] for r in first["items"] + second["items"]))
        self.assertEqual(self.db.read_bytes(), before)
        missing = self.root / "missing.db"
        with self.assertRaises((FileNotFoundError, sqlite3.OperationalError)):
            CatalogV3UseCase(missing)
        self.assertFalse(missing.exists())

    def test_card_fields_and_provenance(self):
        card = self.catalog.present("K01", SearchCriteria())
        expected = dict(versionId="K01", name="示例 K75 · 静音红轴", category="keyboard", modelId="M1",
                        brand="示例", modelName="示例 K75", variantLabel="静音红轴", simulated=False,
                        priceMinFen=29900, priceMaxFen=29900, priceFen=29900, subtotalFen=29900,
                        priceBasis="video_estimate", source="video_estimate", units=1, packSize=1,
                        layout="75%", wireless=True, numpad=False, quiet=True, switchName="静音红轴",
                        colorFamily="粉色", color="#aabbcc", matchTier="confirmed", unknownWarnings=[])
        self.assertEqual({k: card[k] for k in expected}, expected)
        specs = card["coreSpecs"]
        self.assertEqual(len(specs), 24)
        self.assertEqual(specs.keys(), KEYBOARD_SCHEMA.keys())
        self.assertEqual(specs["layout_pct"], dict(labelZh="配列", value=75, raw="75%", unit="%", unknown=False))
        self.assertEqual(specs["connectivity"]["value"], "tri_mode")
        self.assertIsNone(specs["front_height_mm"]["value"])
        self.assertIn("front_height_mm", card["unknownCoreFields"])
        self.assertCountEqual(card["unknownCoreFields"], [k for k, v in specs.items() if v["unknown"]])
        for facet, text in (("soundImpression", "轻柔"), ("pros", "做工扎实"), ("cons", "略重")):
            self.assertEqual(card["narratives"][facet], [
                dict(text=text, quote="原话" + text, sourceBvid="BV1", sourceTs="2-3")
            ])
        self.assertIn("轻柔", card["matchSummary"])
        missing = self.catalog.present("K04", SearchCriteria())
        self.assertIn("做工扎实", missing["matchSummary"])
        for key in ("priceFen", "wireless", "quiet", "numpad", "layout"):
            self.assertIsNone(missing[key])

    def test_individual_hard_constraints_and_only_requested_unknowns(self):
        for key, value in {**FILTERS, "layout": "75%", "quiet": True, "maxFen": 29900,
                           "wireless": "must", "numpad": False}.items():
            with self.subTest(key=key):
                rows = self.browse(**{key: value})
                extra = {"maxFen": "K02", "wireless": "K03", "numpad": "K03"}.get(key)
                self.assertCountEqual(ids(rows), ["K01", "K04"] + ([extra] if extra else []))
                card = rows["items"][-1]
                self.assertEqual((card["versionId"], card["matchTier"]), ("K04", "lenient_unknown"))
                self.assertEqual(len(card["unknownWarnings"]), 1)
                self.assertNotIn("price_basis", str(card["unknownWarnings"]))
                self.assertTrue(rows["items"][0]["matchedEvidence"]["attributes"])
                self.assertFalse(rows["items"][0]["unknownWarnings"])
        self.assertEqual(ids(self.browse(minFen=30000, maxFen=40000)), ["K03", "K04"])
        self.assertEqual(ids(self.browse(**FILTERS)), ["K01", "K04"])
        self.assertEqual(ids(self.browse(colors=["粉色"])), ["K01", "K02"])
        self.assertEqual(ids(self.browse(colors=["极夜"])), ["K03"])
        self.assertCountEqual(ids(self.browse(colors=["粉色", "白色"])), ["K01", "K02", "K03"])
        self.assertEqual(self.browse(colors=["橙色"])["total"], 0)
        self.assertEqual(self.browse(colors=["红色"])["total"], 0)

    def test_exact_id_lookup_respects_hard_constraints(self):
        self.assertEqual(ids(self.browse(query="K03")), ["K03"])
        self.assertEqual(ids(self.browse(query="K03", maxFen=30000)), [])

    def test_bm25_dynamic_highlight_and_deduplicated_details(self):
        for query in ("彩虹灯条", "麻将音"):
            with self.subTest(query=query):
                first = self.browse(query=query)
                second = self.browse(page=2, query=query)
                self.assertEqual((first["total"], second["total"], first["catalogSize"]), (1, 1, 14))
                self.assertEqual(first["excluded"], {"未入选": 13})
                self.assertEqual(ids(second), [])
                card = first["items"][0]
                self.assertEqual(card["versionId"], "K03")
                self.assertIn(query, card["matchSummary"])
                self.assertFalse(card["unknownWarnings"])
                details = card["longTailSpecs"]
                self.assertEqual(len(details), 60)
                self.assertEqual(len({(r["key"], r["value"]) for r in details}), 60)
                self.assertIn(dict(key="灯效", value="彩虹灯条"), details)

    def test_sorting_recommendation_and_alternative(self):
        for preference, first in (("price", "K02"), ("price_desc", "K14"), ("quiet", "K01")):
            with self.subTest(preference=preference):
                rows = [item for page in (1, 2) for item in self.browse(page, preference=preference)["items"]]
                self.assertEqual((rows[0]["versionId"], rows[-1]["versionId"]), (first, "K04"))
                if preference != "quiet":
                    prices = [item["priceFen"] for item in rows[:-1]]
                    self.assertEqual(prices, sorted(prices, reverse=preference == "price_desc"))
        criteria = SearchCriteria(equalPriorityGroups=[["quiet", "price"]])
        pair = self.catalog.recommend("keyboard", criteria)
        self.assertCountEqual(ids(pair), ["K01", "K02"])
        self.assertNotIn(pair["alternative"]["versionId"], ids(pair))
        other = self.catalog.find_alternative("keyboard", criteria, ids(pair))
        self.assertTrue(other["items"])
        self.assertTrue(set(ids(pair)).isdisjoint(ids(other)))

    def test_version_order_difference_and_missing_version(self):
        criteria = SearchCriteria()
        pair = self.catalog.compare_versions("K02", "K01", criteria=criteria)
        self.assertEqual(pair, self.catalog.get_versions(["K02", "K01"], criteria=criteria))
        self.assertEqual(ids(pair), ["K02", "K01"])
        self.assertEqual(pair["difference"], {"priceFen": 10000, "dba": None})
        pair = self.catalog.get_versions(["K01", "K04"], criteria)
        self.assertIsNone(pair["difference"]["priceFen"])
        self.assertEqual(self.catalog.get_versions(["旧版"], criteria)["items"][0]["reason"], "已下架")

    def test_injected_providers_work_inside_a_running_loop(self):
        async def search():
            embeddings = SimpleNamespace(encode=AsyncMock())
            embeddings.encode.side_effect = lambda texts: [[1.0, 0.0] for _ in texts]
            reranker = SimpleNamespace(rank=AsyncMock())
            reranker.rank.side_effect = lambda query, docs, size: list(reversed(range(size)))
            catalog = CatalogV3UseCase(self.db, embeddings=embeddings, reranker=reranker)
            result = catalog.browse("keyboard", SearchCriteria(), query="麻将音")
            self.assertEqual(embeddings.encode.await_count, 2)
            reranker.rank.assert_awaited_once()
            self.assertNotEqual(ids(result)[0], "K03")

        asyncio.run(search())

    def test_joint_rejection_is_opt_in_and_per_call_overridable(self):
        async def run():
            plan = QueryPlan("带屏三模", "keyboard", dict(has_screen=True, connectivity="tri_mode"))
            for default in (False, True):
                engine = ProductRecallEngine(self.db, joint_feasibility=default)
                try:
                    base = await engine.recall(plan, mode="rule")
                    override = await engine.recall(plan, mode="rule", joint_feasibility=not default)
                    strict, loose = (base, override) if default else (override, base)
                    self.assertEqual([row["version_id"] for row in loose.results], ["K04"])
                    self.assertEqual((strict.results, strict.checked, strict.rejected_total), ([], 14, 14))
                    self.assertEqual((strict.hard_matched_total, strict.unknown_passed_total), (0, 0))
                finally:
                    await engine.aclose()

        asyncio.run(run())
        self.assertEqual(self.browse(connectivity="tri_mode", hasScreen=True)["total"], 0)

    def test_joint_gate_preserves_partial_observations(self):
        async def run():
            engine = ProductRecallEngine(self.db, joint_feasibility=True)
            try:
                # 第一组从未同时测量；第二组每一对都有实证，但不存在三项全测的版本。
                for hard in (dict(weight_g=900, polling_rate_hz=1000),
                             dict(weight_g=900, front_height_mm=18, battery_mah=4000)):
                    plan = QueryPlan("局部实测", "keyboard", hard)
                    response = await engine.recall(plan, mode="bm25", top_k=14)
                    self.assertEqual((response.hard_matched_total, response.unknown_passed_total), (0, 14))
                    self.assertEqual(engine.recall_sync(plan, top_k=14).results, response.results)
            finally:
                await engine.aclose()

        asyncio.run(run())


class TextSearchTests(unittest.TestCase):
    """用不同版本分别提供标题、长尾规格和评测证据，另保留完全不相关的对照。"""

    def setUp(self):
        self.db = Path(self.enterContext(tempfile.TemporaryDirectory())) / "catalog_v3.db"
        with closing(sqlite3.connect(self.db)) as db:
            create_schema(db)
            register_schema(db, "keyboard", KEYBOARD_SCHEMA)
            normalizer = Normalizer(db, "keyboard")
            source = dict(source_bvid="BV1", source_ts="1", inherited_from_model=0)

            def add(key, name, label, price, sound, specs=None):
                model = dict(model_id=key.split("__")[0], brand="黑爵", model_name=name,
                             category="keyboard", aliases=[], data_tier="experimental_v3",
                             source_video_count=1, updated_at="2026")
                save_model(db, model)
                rows = [dict(normalizer.attribute(k, v), **source, source_quote=v)
                        for k, v in {"价格": f"{price}元", **(specs or {})}.items()]
                save_version(db, model, normalizer.fields, version_id=key, label=label,
                             attributes=rows, raw_keys=[], clips=[],
                             narratives=[dict(facet="sound_impression", text=sound, quote=sound, **source)])

            add("KM0020__彩屏", "AK820 Max", "彩屏", 399, "声音清脆")
            add("KM0041__标准", "AK870", "标准", 299, "低沉的麻将音", {"屏幕类型": "TFT彩屏", "静音": "是"})
            add("KM0017__静音红轴_abcd", "A98", "静音红轴", 199, "静音效果好")
            add("KM0002__青轴", "K75", "青轴", 99, "机身存在的杂音", {"灯光": "多彩背光"})
            for i in range(13):
                add(f"SP{i:02}", f"声浪{i}", "标准", 100 + i, "像海浪音，适合安静的办公室")
            db.commit()
        self.catalog = CatalogV3UseCase(self.db)

    def browse(self, query, page=1, **criteria):
        return self.catalog.browse("keyboard", SearchCriteria(**criteria), page, query)

    def test_title_and_long_tail_are_both_searchable_before_filtering_and_sorting(self):
        result = self.browse("彩屏")
        self.assertEqual(ids(result), ["KM0020__彩屏", "KM0041__标准"])
        self.assertIn("TFT彩屏", result["items"][1]["matchSummary"])
        self.assertEqual(ids(self.browse("彩屏", preference="price")), ["KM0041__标准", "KM0020__彩屏"])
        self.assertEqual(ids(self.browse("彩屏", maxFen=30000)), ["KM0041__标准"])

    def test_zero_relevance_and_honest_totals(self):
        for query in ("不存在的乱码xyz999", "xyz999"):
            with self.subTest(query=query):
                empty = self.browse(query)
                self.assertEqual((empty["status"], empty["total"], empty["items"]), ("empty", 0, []))
                self.assertEqual((empty["catalogSize"], empty["checked"]), (17, 17))
        hit = self.browse("麻将音")
        self.assertEqual(ids(hit), ["KM0041__标准"])
        self.assertEqual((hit["total"], hit["checked"], hit["catalogSize"]), (1, 17, 17))
        self.assertEqual(sum(hit["excluded"].values()), 16)

    def test_frequent_query_with_zero_idf_still_paginates_actual_hits(self):
        first, second = self.browse("海浪音"), self.browse("海浪音", page=2)
        self.assertEqual((first["total"], second["total"], first["checked"]), (13, 13, 17))
        self.assertEqual((len(first["items"]), len(second["items"])), (12, 1))
        self.assertCountEqual(ids(first) + ids(second), [f"SP{i:02}" for i in range(13)])

    def test_chinese_keyword_prefers_evidence_but_exact_id_or_prefix_shows_id(self):
        key = "KM0017__静音红轴_abcd"
        result = self.browse("静音")
        self.assertCountEqual(ids(result), [key, "KM0041__标准"])
        for card in result["items"]:
            self.assertIn("静音", card["matchSummary"])
            self.assertNotIn("版本编号", card["matchSummary"])
        for query in (key, "km0017"):
            with self.subTest(query=query):
                found = self.browse(query)
                self.assertEqual(ids(found), [key])
                self.assertEqual(found["items"][0]["matchSummary"], f"版本编号：{key}")

    def test_semantic_evidence_needs_a_relevant_vector_and_no_degradation(self):
        async def encode(texts):
            return [[1., 0.] if "AK870" in t or t == "耳语" else [0., 1.] for t in texts]

        embeddings = SimpleNamespace(encode=AsyncMock(side_effect=encode))
        catalog = CatalogV3UseCase(self.db, embeddings=embeddings)
        self.assertEqual(ids(catalog.browse("keyboard", SearchCriteria(), query="耳语")), ["KM0041__标准"])
        embeddings.encode.side_effect = RuntimeError("向量服务离线")
        self.assertEqual(ids(catalog.browse("keyboard", SearchCriteria(), query="耳语")), [])
        self.assertEqual(ids(catalog.browse("keyboard", SearchCriteria(), query="麻将音")), ["KM0041__标准"])


class ApiTests(CatalogCase):
    def test_composition_switch_and_real_knowledge_without_model(self):
        with patch.dict(os.environ, KEYMIND_CATALOG_V3=str(self.db), KEYMIND_SNAPSHOT_DIR="",
                        KEYMIND_MEDIA_V3_DIR=str(self.media), KEYMIND_AUDIO_V3_ROOT=str(self.audio),
                        KEYMIND_VOICE="0", KEYMIND_VOICE_LOG="0", KEYMIND_MEDIA_REVIEW="0",
                        KEYMIND_MODEL="", KEYMIND_EMBEDDING_MODEL="", KEYMIND_RERANK_MODEL=""):
            from backend.composition import build

            with TestClient(build()) as client:
                features = client.get("/api/v1/features").json()
                self.assertEqual(features["catalogMode"], "v3")
                self.assertFalse(features["mediaReview"])
                self.assertFalse(features["simulatedCatalog"])
                self.assertFalse(features["agent"])
                first = client.post(BROWSE, json=REQUEST).json()["items"][0]
                self.assertEqual(client.get(first["recording"]).content, self.wav)
                self.assertEqual(client.get(first["realPhotoUrl"]).status_code, 200)
                for term in ("Gasket", "三模"):
                    result = client.get(LOOKUP, params={"term": term}).json()
                    self.assertEqual(result["status"], "ok")
                    self.assertIn(term, result["items"][0]["title"])
            os.environ.pop("KEYMIND_CATALOG_V3")
            os.environ["KEYMIND_MEDIA_REVIEW"] = "1"
            legacy = ("旧版", [Version("OLD", "keyboard", "旧款", ())], [])
            with patch("backend.composition.load_config"), patch("backend.composition.snapshot", return_value=legacy):
                with TestClient(build()) as client:
                    flags = client.get("/api/v1/features").json()
                    self.assertEqual(flags["catalogMode"], "legacy")
                    self.assertTrue(flags["mediaReview"])
                    self.assertTrue(flags["simulatedCatalog"])
                    self.assertEqual(ids(client.post(BROWSE, json=REQUEST).json()), ["OLD"])
                    self.assertEqual(client.get(first["realPhotoUrl"]).status_code, 404)
                    self.assertEqual(client.head(first["recording"]).status_code, 404)

    def test_browse_versions_and_coming_soon(self):
        client = self.client()
        rows = client.post(BROWSE, json=dict(REQUEST, criteria=FILTERS)).json()
        self.assertEqual((rows["requestId"], rows["categoryStatus"]), ("预览", "ready"))
        self.assertEqual(ids(rows), ["K01", "K04"])
        self.assertEqual(rows["items"][0]["appearance3d"], self.appearance)
        invalid = dict(REQUEST, criteria=dict(switchType="不支持"))
        self.assertEqual(client.post(BROWSE, json=invalid).status_code, 422)
        result = client.post("/api/v1/catalog/versions", json={
            "requestId": "对比", "versionIds": ["K03", "K01"], "compare": True,
        }).json()
        self.assertEqual(ids(result), ["K03", "K01"])
        self.assertEqual(result["difference"]["priceFen"], 10000)
        self.assertEqual(len(result["items"][0]["coreSpecs"]), 24)
        for category in ("keycap", "switch"):
            response = client.post(BROWSE, json=dict(REQUEST, category=category)).json()
            expected = dict(status="coming_soon", categoryStatus="coming_soon", items=[], total=0,
                            checked=0, catalogSize=0, excluded={}, catalogRevision=self.catalog.revision,
                            difference=dict(priceFen=None, dba=None))
            self.assertEqual({key: response[key] for key in expected}, expected)

    def test_semantic_preview_and_stream_keep_rich_cards_and_query(self):
        with patch.dict(os.environ, KEYMIND_SEMANTIC_PREVIEW="0"):
            client = self.client(semantic_preview=SemanticPreviewer(v3=True))
        request = dict(REQUEST, transcript="线性轴，铝合金外壳，Gasket，三模，要旋钮，不要屏幕")
        preview = "/api/v1/catalog/preview"
        result = client.post(preview, json=request).json()
        self.assertEqual({k: result["criteria"][k] for k in FILTERS}, FILTERS)
        self.assertEqual(ids(result), ["K01", "K04"])
        legacy = SemanticPreviewer(v3=False).preview_sync(request["transcript"], SearchCriteria(), "keyboard")
        self.assertTrue(all(getattr(legacy.criteria, k) is None for k in FILTERS))
        for category, status in (("keyboard", "ready"), ("keycap", "coming_soon")):
            response = client.post(preview + "/stream", json=dict(REQUEST, category=category, query="麻将音"))
            self.assertEqual(response.status_code, 200)
            self.assertIn("event: done", response.text)
            snapshot = next(json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: "))
            self.assertEqual(snapshot["categoryStatus"], status)
            if category == "keyboard":
                self.assertEqual(ids(snapshot)[0], "K03")
                self.assertEqual(len(snapshot["items"][0]["coreSpecs"]), 24)
                self.assertIn("麻将音", snapshot["items"][0]["matchSummary"])
            else:
                self.assertEqual(snapshot["items"], [])

    def test_lookup_returns_two_valid_cards_or_empty(self):
        cards = [dict(title="三模连接", category="键盘", keywords=["三模"], summary="连接方式",
                      status="published", revoked=i == 0, sourceId="测试来源", passageId=str(i))
                 for i in range(4)]
        client = self.client(knowledge=Knowledge(cards))
        reply = client.get(LOOKUP, params={"term": "三模", "category": "keyboard"}).json()
        self.assertEqual((reply["status"], reply["query"]), ("ok", "三模"))
        self.assertEqual(len(reply["items"]), 2)
        self.assertNotIn("0", [row["passageId"] for row in reply["items"]])
        self.assertEqual(self.client().get(LOOKUP, params={"term": "三模"}).json(),
                         dict(query="三模", status="empty", items=[]))
        for params in ({"term": ""}, {"term": "甲" * 81}, {"term": "三模", "category": "mouse"}):
            self.assertEqual(client.get(LOOKUP, params=params).status_code, 422)

    def test_manifest_and_hardware_fallback(self):
        a, b, c, d = self.catalog.get_versions(["K01", "K02", "K03", "K04"], SearchCriteria())["items"]
        self.assertEqual(a["appearance3d"], self.appearance)
        self.assertEqual(a["studioRenderUrl"], f"{MEDIA}/studio/{self.studio_sha}.webp")
        self.assertEqual(a["realPhotoUrl"], f"{MEDIA}/photos/{self.photo_sha}.webp")
        self.assertEqual(a["photo"], a["studioRenderUrl"])
        self.assertEqual(b["photo"], a["photo"])
        self.assertEqual(c["photo"], a["realPhotoUrl"])
        self.assertEqual([item["photoLevel"] for item in (a, b, c, d)],
                         ["color_match", "color_match", "model_ref", "none"])
        self.assertIsNone(d["photo"])
        no_manifest = CatalogV3UseCase(self.db, media_dir=self.root / "empty")
        fallback = no_manifest.present("K01", SearchCriteria())["appearance3d"]
        self.assertEqual((fallback["layout_pct"], fallback["case_material"], fallback["has_knob"]),
                         (75, "aluminum", True))
        with manifest.edit_manifest(self.media) as data:
            entry = data["entries"][manifest.entry_key("M1", "粉色")]
            entry.update(selected_photo_sha="a" * 64, studio_render_sha="../outside")
        absent = CatalogV3UseCase(self.db, media_dir=self.media).present("K01", SearchCriteria())
        self.assertEqual((absent["photoLevel"], absent["realPhotoUrl"], absent["studioRenderUrl"]),
                         ("none", None, None))

    def test_same_version_clips_only_and_http_ranges(self):
        client = self.client()
        first, missing, packed = self.catalog.get_versions(["K01", "K02", "K03"], SearchCriteria())["items"]
        self.assertEqual((missing["audioClips"], missing["recording"]), ([], None))
        self.assertEqual(len(self.catalog.clip_paths), 2)
        for item, content in ((first, self.wav), (packed, self.packed)):
            clip, = item["audioClips"]
            self.assertEqual(clip["url"], f"{MEDIA}/clips/{clip['id']}")
            self.assertEqual(item["recording"], clip["url"])
            self.assertIn(clip["id"], self.catalog.clip_paths)
            self.assertTrue(clip["label"])
            self.assertEqual([clip[k] for k in ("durationSec", "sourceBvid", "startSec", "endSec")],
                             [1, "BV1", 2, 3])
            self.assertNotIn("path", clip)
            self.assertEqual(client.head(clip["url"]).status_code, 200)
            response = client.get(clip["url"], headers={"Range": "bytes=0-15"})
            self.assertEqual((response.status_code, response.content), (206, content[:16]))
            self.assertEqual(response.headers["Content-Range"], f"bytes 0-15/{len(content)}")
        (self.audio / "typing.wav").unlink()
        self.assertEqual(client.get(first["recording"]).status_code, 404)
        stale = self.catalog.present("K01", SearchCriteria())
        self.assertEqual((stale["audioClips"], stale["recording"]), ([], None))

    def test_conflicting_or_ambiguous_audio_attribution_is_not_registered(self):
        clips = [dict(path="typing.wav", **fields) for fields in (
            dict(version_id="K01"), dict(attributed_switch="静音红轴"),
            dict(needs_attribution=True), dict(attribution_status="multi_switch_ambiguous"),
        )]
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("UPDATE product_versions SET audio_clips_json=? WHERE version_id='K02'",
                       (json.dumps(clips),))
            db.commit()
        catalog = CatalogV3UseCase(self.db, audio_root=self.audio)
        first, second = catalog.get_versions(["K01", "K02"])["items"]
        self.assertTrue(first["recording"])
        self.assertEqual((second["audioClips"], second["recording"]), ([], None))

    def test_studio_webp_without_system_mime_mapping(self):
        client = self.client()
        url = f"{MEDIA}/studio/{self.studio_sha}.webp"
        with patch("starlette.responses.guess_type", return_value=(None, None)):
            for request in (client.get, client.head):
                self.assertEqual(request(url).headers["content-type"], "image/webp")

    def test_media_allowlist_and_traversal(self):
        client = self.client()
        for kind, name in (("photos", self.photo_sha + ".webp"), ("studio", self.studio_sha + ".webp"),
                           ("audio", self.audio_sha + ".wav")):
            url = f"{MEDIA}/{kind}/{name}"
            response = client.get(url)
            self.assertEqual((response.status_code, response.content),
                             (200, (self.media / kind / name).read_bytes()))
            self.assertEqual(client.head(url).status_code, 200)
        self.assertEqual(client.get(url, headers={"Range": "bytes=0-15"}).status_code, 206)
        for path in ("photos/%2e%2e%2fmanifest.json", "photos/%2e%2e%5cmanifest.json",
                     "clips/%2e%2e%5coutside.wav", "clips/typing.wav", "clips/" + "f" * 64 + ".wav",
                     "photos/" + "b" * 64 + ".webp", "photos/" + self.photo_sha + ".exe",
                     "unknown/" + self.photo_sha + ".webp", "audio/manifest.json"):
            with self.subTest(path=path):
                self.assertEqual(client.get(f"{MEDIA}/{path}").status_code, 404)
        linked = self.media / "photos" / ("c" * 64 + ".webp")
        linked.hardlink_to(self.root / "outside.wav")
        self.assertEqual(client.get(f"{MEDIA}/photos/{linked.name}").status_code, 404)


if __name__ == "__main__":
    unittest.main()
