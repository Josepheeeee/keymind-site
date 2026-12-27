"""实验台账的 v3.2 离线回归，不依赖 E 盘或已发布目录。"""

import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.experimental_v3.ingest import build_catalog, ingest_product
from backend.experimental_v3.normalize import Normalizer
from backend.experimental_v3.schema import Field, KEYBOARD_SCHEMA, create_schema, register_schema
from backend.experimental_v3.store import save_model, save_version


def spec(field, value, unit="", source="BV1", **extra):
    return dict(field=field, value=value, unit=unit, start_sec=1.25, end_sec=3,
                source_id=source, quote=f"{field}原话{value}", **extra)


def block(name, *rows, color=""):
    return dict(switch_name=name, color_name=color, specs=[
        dict(r, switch_name=name, color_name=color) for r in rows
    ])


def product(*variants, **extra):
    return dict(schema_version="v3.2", category="键盘", product_id="KM0001", brand="示例",
                model="K75", sources=[{"source_id": "BV1"}], variant_specs=list(variants),
                **extra)


def audio(label, file, source="BV1", kind="switch"):
    return dict(variant_label=label, variant_type=kind, attribution_status="attributed",
                clips=[dict(path=file, source_id=source, attributed_switch=label,
                            duration_sec=4.5, score=90)])


class CatalogTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        create_schema(self.db)
        register_schema(self.db, "keyboard", KEYBOARD_SCHEMA)
        self.normalizer = Normalizer(self.db, "keyboard")

    def ingest(self, data):
        return ingest_product(self.db, data, self.normalizer, "2026-12-27T00:00:00Z")

    def rows(self, table):
        return self.db.execute(f"SELECT * FROM {table}").fetchall()

    def test_snapshot_staged_in_output_directory_and_cleaned_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "products"
            source.mkdir()
            output = Path(tmp).resolve() / "catalog" / "result.db"
            data = product(shared_specs={"配列": [spec("配列", "75%")]})
            (source / "input.json").write_text(json.dumps(data), encoding="utf-8")
            with patch("backend.experimental_v3.ingest.sqlite3.connect", wraps=sqlite3.connect) as connect:
                build_catalog(source, output)
                staged = Path(connect.call_args.args[0])
                self.assertEqual(staged.parent, output.parent)
                self.assertNotEqual(staged, output)
                self.assertFalse(staged.exists())
                before = output.read_bytes()
                with patch.object(Path, "replace", side_effect=PermissionError):
                    with self.assertRaises(PermissionError):
                        build_catalog(source, output)
                self.assertEqual(list(output.parent.iterdir()), [output])
                self.assertEqual(output.read_bytes(), before)

    def test_connectivity_modes_and_ambiguous_choices(self):
        for value, expected in [
            ("有线、无线、蓝牙三模", "tri_mode"), ("蓝牙、2.4G、USB", "tri_mode"),
            ("蓝牙、2.4g、Type-C", "tri_mode"), ("有线、无线、蓝牙", "tri_mode"),
            ("无线、有线、蓝牙", "tri_mode"), ("三模热插拔", "tri_mode"),
            ("蓝牙、2.4G", "dual_mode"), ("有线连接和蓝牙无线", "dual_mode"),
            ("有线、蓝牙", "dual_mode"), ("有线", "wired_only"), ("蓝牙", "wireless"),
            ("单模", None), ("单模和三模可选", None), ("双模或三模", None),
            ("不支持三模", None), ("USB接收器", None),
        ]:
            with self.subTest(value=value):
                row = self.normalizer.attribute("连接方式", value)
                self.assertEqual(row["value_norm_str"], expected)
                self.assertEqual(row["attr_tier"], "core_normalized" if expected else "long_tail_raw")

    def test_silent_switch_evidence_is_scoped_and_traceable(self):
        self.ingest(product(
            block("静音月白", spec("手感", "轻", source="BV月白")),
            block("轻音轴", spec("轴体类型", "轻压力静音轴", source="BV轻音")),
            block("绿轴", spec("轴体类型", "静音线性轴", source="BV绿")),
            block("红轴", spec("手感", "静音"), spec("旋钮功能", "静音")),
            block("非静音轴", spec("轴体类型", "不静音")),
            block("青轴", spec("轴体类型", "非静音轴")),
            block("茶轴", spec("是否静音", "否")),
        ))
        flags = self.db.execute("""SELECT switch_name_norm, a.* FROM version_attributes a
            JOIN product_versions USING(version_id) WHERE canonical_key='quiet_flag'""").fetchall()
        self.assertEqual({f["switch_name_norm"]: f["value_norm_str"] for f in flags},
                         {"静音月白轴": "true", "轻音轴": "true", "绿轴": "true", "茶轴": "false"})
        for row in flags:
            self.assertEqual(row["attr_tier"], "core_normalized")
            self.assertEqual(row["inherited_from_model"], 0)
            self.assertEqual(row["source_ts"], "1.25-3")
        self.assertEqual({(r["raw_key"], r["value_raw"], r["source_bvid"], r["source_quote"])
                          for r in flags if r["value_norm_str"] == "true"},
                         {("switch_name", "静音月白", "BV月白", "手感原话轻"),
                          ("轴体类型", "轻压力静音轴", "BV轻音", "轴体类型原话轻压力静音轴"),
                          ("轴体类型", "静音线性轴", "BV绿", "轴体类型原话静音线性轴")})
        attrs = self.rows("version_attributes")
        self.assertTrue(any(r["canonical_key"] == "switch_type" and r["value_norm_str"] == "linear"
                            for r in attrs))
        for row in self.rows("product_versions"):
            unknown = json.loads(row["unknown_core_fields_json"])
            self.assertEqual("quiet_flag" in unknown, row["switch_name_norm"] in {"红轴", "非静音轴", "青轴"})

    def test_shared_silent_type_is_not_repeated_across_different_named_switches(self):
        shared = {"轴体类型": [spec("轴体类型", "线性静音轴")]}
        self.ingest(product(block("天空V3", spec("手感", "爽脆")),
                            block("静音红轴", spec("手感", "柔和")), shared_specs=shared))
        self.ingest(dict(product(shared_specs=shared), product_id="KM0002"))
        rows = self.db.execute("""SELECT switch_name_norm,inherited_from_model FROM version_attributes
            JOIN product_versions USING(version_id) WHERE canonical_key='quiet_flag'""")
        self.assertEqual({tuple(r) for r in rows}, {("静音红轴", 0), (None, 1)})

    def test_chinese_layout_rewrites_preserve_raw_values(self):
        for value, layout in [("九八", 98), ("九八配列", 98), ("八七", 87),
                              ("六八", 68), ("标准六八", 68), ("全尺寸", 100)]:
            with self.subTest(value=value):
                row = self.normalizer.attribute("配列", value)
                self.assertEqual((row["canonical_key"], row["value_norm_num"], row["unit"]),
                                 ("layout_pct", layout, "%"))
                self.assertEqual((row["value_raw"], row["asr_corrected"]), (value, 1))

    def test_numpad_derived_only_from_supported_effective_layouts(self):
        layouts = {98: "true", 100: "true", 104: "true", 108: "true", 60: "false", 65: "false",
                   68: "false", 75: "false", 80: "false", 84: "false", 87: "false"}
        variants = [block(str(n), spec("配列", str(n))) for n in (*layouts, 71)]
        self.ingest(product(*variants, shared_specs={"配列": [spec("配列", "九八")]}))
        flags = [r for r in self.rows("version_attributes") if r["canonical_key"] == "has_numpad"]
        self.assertEqual(len(flags), len(layouts))
        self.assertEqual({int(r["value_raw"]): r["value_norm_str"] for r in flags}, layouts)
        for r in flags:
            self.assertEqual((r["raw_key"], r["inherited_from_model"], r["unit"],
                              r["value_norm_num"], r["value_norm_num_max"]),
                             ("layout_pct_derived", 0, None, None, None))
        for row in self.rows("product_versions"):
            self.assertEqual("has_numpad" in json.loads(row["unknown_core_fields_json"]),
                             row["switch_name_norm"] == "71轴")

    def test_explicit_numpad_precedes_derivation_and_layout_conflicts_survive(self):
        shared = {"配列": [spec("配列", "九八", source="BV98"), spec("配列", "八七", source="BV87")]}
        self.ingest(product(block("甲轴", spec("小键盘", "无")), block("乙轴", spec("价格", "200")),
                            shared_specs=shared))
        self.ingest(dict(product(block("丙轴", spec("配列", "75%")),
                                 shared_specs={"数字区": [spec("数字区", "有")]}), product_id="KM0002"))
        rows = self.db.execute("""SELECT switch_name_norm,raw_key,value_norm_str,inherited_from_model,
            source_bvid,source_ts,source_quote FROM version_attributes JOIN product_versions
            USING(version_id) WHERE canonical_key='has_numpad'""")
        self.assertCountEqual([tuple(r) for r in rows], [
            ("甲轴", "小键盘", "false", 0, "BV1", "1.25-3", "小键盘原话无"),
            ("乙轴", "layout_pct_derived", "true", 1, "BV98", "1.25-3", "配列原话九八"),
            ("乙轴", "layout_pct_derived", "false", 1, "BV87", "1.25-3", "配列原话八七"),
            ("丙轴", "数字区", "true", 1, "BV1", "1.25-3", "数字区原话有"),
        ])

    def test_keycap_ppt_correction_is_token_safe(self):
        for value in ("PPT", "PPT热升华", "高含量PPT", "双色PPT", "ppt二色"):
            with self.subTest(value=value):
                row = self.normalizer.attribute("键帽材质", value)
                self.assertEqual((row["value_raw"], row["asr_corrected"], row["value_norm_str"]),
                                 (value, 1, "pbt"))
        for value in ("PPPT", "PPTX", "双色PPTX", "APPT", "PPT加PC透明"):
            self.assertEqual(self.normalizer.attribute("键帽", value)["attr_tier"], "long_tail_raw")
        self.assertEqual(self.normalizer.attribute("键帽材质", "PBT")["asr_corrected"], 0)

    def test_hotswap_phrases_are_field_specific(self):
        for value in ("全键支持", "全键轴座热插拔", "支持三脚和五脚轴", "五脚热插拔"):
            self.assertEqual(self.normalizer.attribute("热插拔", value)["value_norm_str"], "true", value)
        for value in ("非全键", "焊接"):
            self.assertEqual(self.normalizer.attribute("热插拔", value)["value_norm_str"], "false", value)
            self.assertIsNone(self.normalizer.attribute("屏幕", value)["canonical_key"])
        self.assertIsNone(self.normalizer.attribute("热插拔", "焊接或热插拔可选")["canonical_key"])

    def test_switch_socket_and_installation_evidence_is_distinct_from_other_modules(self):
        for field, text, expected in [
            ("轴体安装方式", "焊接", "false"), ("轴体安装方式", "热插拔", "true"),
            ("轴座", "凯华热插拔轴座", "true"), ("轴座", "热插拔", "true"),
            ("轴座", "凯华", None), ("轴座", "五角", None), ("轴座", "有", None),
            ("旋钮", "热插拔", None), ("屏幕", "热插拔", None), ("连接方式", "三模热插拔", "tri_mode"),
        ]:
            with self.subTest(field=field, text=text):
                row = self.normalizer.attribute(field, text)
                self.assertEqual(row["value_norm_str"], expected)
                if expected in ("true", "false"):
                    self.assertEqual(row["canonical_key"], "hotswap")

    def test_leaf_spring_gasket_and_standalone_gas(self):
        for value in ("板簧gasket", "板簧Gasket结构"):
            self.assertEqual(self.normalizer.attribute("结构", value)["value_norm_str"], "leaf_spring")
        gas = self.normalizer.attribute("结构", "gas")
        self.assertEqual((gas["value_norm_str"], gas["asr_corrected"], gas["value_raw"]),
                         ("gasket", 1, "gas"))
        for value in ("gasoline", "板簧或Gasket", "非gasket"):
            self.assertIsNone(self.normalizer.attribute("结构", value)["canonical_key"])

    def test_same_switch_different_configurations_and_stable_ids(self):
        variants = [
            block("收割者", spec("连接", "有线")),
            block("收割者轴体", spec("连接方式", "有线")),
            block("收割者轴", spec("连接方式", "三模")),
            block("收割者轴", spec("电池容量", "4000", "mAh"), spec("版本", "标准版")),
            block("收割者轴", spec("电池", "8000mAh"), spec("版本", "Pro")),
            block("收割者轴", spec("电池容量", "8000", "mAh"), spec("版本", "标准版")),
            block("青轴", spec("连接", "三模")),
        ]
        self.ingest(product(*variants))
        cards = self.rows("product_versions")
        self.assertEqual(len(cards), 6)
        self.assertTrue(all(c["version_id"].startswith("KM0001__") for c in cards))
        merged = [c for c in cards if len(json.loads(c["raw_variant_keys_json"])) == 2]
        self.assertEqual([c["switch_name_norm"] for c in merged], ["收割者轴"])
        other = product(*reversed(variants))
        other["product_id"] = "KM0002"
        self.ingest(other)
        self.assertEqual({c["version_id"].replace("KM0001", "KM0002") for c in cards},
                         {c["version_id"] for c in self.rows("product_versions")
                          if c["model_id"] == "KM0002"})

    def test_km0028_anonymous_config_prefixes_and_duplicate_reaper(self):
        self.ingest(product(
            block("", spec("单模版首发价", "99", "元", price_clue="首发售价单模版99起售"),
                  spec("三模版首发价", "199", "元", price_clue="三模版199起售")),
            block("收割者轴", spec("三模版价格", "199", "元")),
            block("收割者", spec("价格", "199", "元", "BV2")),
            shared_specs={"连接": [spec("连接", "三模")]},
        ))
        cards = self.rows("product_versions")
        self.assertEqual(len(cards), 3)
        self.assertEqual([(c["switch_name_norm"], len(json.loads(c["raw_variant_keys_json"])))
                          for c in cards if c["switch_name_norm"]], [("收割者轴", 2)])
        self.assertEqual({(c["price_min_fen"], c["price_max_fen"]) for c in cards
                          if not c["switch_name_norm"]}, {(9900, None), (19900, None)})
        single, = [c for c in cards if c["variant_label"] == "单模"]
        self.assertIn("connectivity", json.loads(single["unknown_core_fields_json"]))
        doc = self.db.execute("SELECT doc_structured_text FROM version_search_docs WHERE version_id=?",
                              (single["version_id"],)).fetchone()[0]
        self.assertNotIn("tri_mode", doc)

    def test_accessory_prices_do_not_replace_the_keyboard_offer(self):
        self.ingest(product(
            block("安尼亚", spec("价格", "2", "元左右", price_clue="两块钱没见到第二颗这样的轴")),
            block("棱镜轴", spec("改装弹簧", "一包", price_clue="38元")),
            shared_specs={"价格": [spec("价格", "299", "元")]},
        ))
        for card in self.rows("product_versions"):
            self.assertEqual((card["price_min_fen"], card["price_max_fen"]), (29900, 29900))
        tail = {r["value_raw"] for r in self.rows("version_attributes") if not r["canonical_key"]}
        self.assertTrue({"2", "38元"} <= tail)

    def test_explicit_config_overrides_shared_and_all_price_sources_survive(self):
        self.ingest(product(
            block("蓝轴", spec("有线版价格", "219", "元"), spec("有线版售价", "249", "元", "BV2"),
                  spec("三模版价格", "399", "元")),
            shared_specs={"连接方式": [spec("连接方式", "三模")], "价格": [spec("价格", "599", "元")]},
        ))
        rows = self.db.execute("SELECT * FROM product_versions JOIN version_search_docs USING(version_id)")
        wired, tri = sorted(rows, key=lambda x: x["price_min_fen"])
        self.assertEqual((wired["price_min_fen"], wired["price_max_fen"]), (21900, 24900))
        self.assertIn("wired_only", wired["doc_structured_text"])
        self.assertNotIn("tri_mode", wired["doc_structured_text"])
        self.assertEqual(tri["price_min_fen"], 39900)
        self.assertEqual(sum(a["canonical_key"] == "price_fen" for a in self.rows("version_attributes")), 5)

    def test_named_and_repeated_sound_in_shared_summaries_is_not_broadcast(self):
        self.ingest(product(
            block("BOX茶V2", spec("声音", "略散", sound_impression="有些许杂音")),
            block("红轴", spec("手感", "轻快")),
            cons=[dict(point="大键有些许杂音", quote="另一个原句", source_id="BV1")],
            classified_segments={"switch_and_keycap": [
                dict(summary="BOX茶V2段落很浅", quote="其他原句", source_id="BV1")]},
        ))
        for doc in self.rows("version_search_docs"):
            for phrase in ("有些许杂音", "段落很浅"):
                self.assertEqual(phrase in doc["doc_full_text"], "红轴" not in doc["version_id"])

    def test_exact_source_quote_beats_an_overlapping_short_name(self):
        self.ingest(product(
            block("TTC静音月白轴", spec("声音", "按键声音很轻", sound_impression="不集中注意力几乎听不清")),
            block("静音月白", spec("声音", "安静", sound_impression="静音")),
            classified_segments={"acoustics_and_foam": [
                dict(summary="静音月白轴按键声音很轻，不集中注意力几乎听不清。",
                     quote="声音原话按键声音很轻", source_id="BV1")]},
        ))
        for doc in self.rows("version_search_docs"):
            self.assertEqual("不集中注意力几乎听不清" in doc["doc_full_text"],
                             "ttc" in doc["version_id"])

    def test_explicit_material_and_capacity_version_prefixes(self):
        self.ingest(product(block("", spec("ABS键帽版价格", "179", "元"),
                                   spec("PBT键帽版价格", "189", "元"),
                                   spec("4000毫安版本价格", "198", "元"),
                                   spec("8000毫安版本价格", "248", "元"))))
        cards = self.rows("product_versions")
        self.assertEqual(sorted(c["price_min_fen"] for c in cards), [17900, 18900, 19800, 24800])
        self.assertEqual(sorted(a["value_norm_num"] for a in self.rows("version_attributes")
                                if a["canonical_key"] == "battery_mah"), [4000, 8000])

    def test_repeated_color_prefix_is_the_same_configuration(self):
        self.ingest(product(
            block("", spec("黑色款质感", "磨砂"), spec("价格", "199"), color="黑色"),
            block("", spec("电泳白版本外壳工艺", "电泳白")),
            block("", spec("首发到手价", "899"), color="电泳白"),
        ))
        cards = self.rows("product_versions")
        self.assertEqual(len(cards), 2)
        self.assertEqual({c["variant_label"]: c["price_min_fen"] for c in cards},
                         {"黑色": 19900, "电泳白": 89900})

    def test_inheritance_precedence_sound_clips_and_search(self):
        self.ingest(product(
            block("紫薇轴", spec("价格", "199.99", "元", sound_impression="独有麻将音")),
            block("雪墨轴", spec("轴心", "长杆", sound_impression="弹片音重")),
            shared_specs={"全套价格": [spec("全套价格", "419~529", "元")],
                          "前高": [spec("前高", "2.2", "cm")]},
            clips_by_variant=[audio("紫薇", "a.wav"), audio("雪墨轴", "b.wav"),
                              audio("紫薇", "x.wav", kind="multi_switch_ambiguous")],
        ))
        rows = self.db.execute("SELECT * FROM product_versions JOIN version_search_docs USING(version_id)")
        cards = {c["switch_name_norm"]: c for c in rows}
        self.assertEqual(set(cards), {"紫薇轴", "雪墨轴"})
        for name, card in cards.items():
            purple = name == "紫薇轴"
            self.assertEqual((card["price_min_fen"], card["price_max_fen"], card["price_basis"]),
                             (*((19999, 19999) if purple else (41900, 52900)), "video_estimate"))
            clips = json.loads(card["audio_clips_json"])
            self.assertEqual([clip["path"] for clip in clips], ["a.wav" if purple else "b.wav"])
            self.assertEqual(clips[0]["duration_sec"], 4.5)
            self.assertIn("前高", card["doc_structured_text"])
            self.assertIn("独有麻将音" if purple else "弹片音重", card["doc_longtail_text"])
            self.assertNotIn("弹片音重" if purple else "独有麻将音", card["doc_full_text"])
            self.assertEqual(card["doc_full_text"], card["doc_structured_text"] + "\n" + card["doc_longtail_text"])
            self.assertEqual(card["doc_sha256"], hashlib.sha256(card["doc_full_text"].encode()).hexdigest())
        self.assertIn("轴心: 长杆", cards["雪墨轴"]["doc_longtail_text"])
        self.assertNotIn("41900", cards["紫薇轴"]["doc_structured_text"])
        attrs = self.rows("version_attributes")
        self.assertEqual(sum(a["inherited_from_model"] for a in attrs), 4)
        self.assertEqual([a["inherited_from_model"] for a in attrs if a["raw_key"] == "价格"], [0])

    def test_same_switch_ambiguous_clips_are_not_broadcast(self):
        self.ingest(product(
            block("冰脉轴", spec("手感", "爽脆", source="BV1")),
            block("冰脉轴", spec("手感", "轻快", source="BV2"), color="冰川蓝"),
            clips_by_variant=[audio("冰脉轴", "blue.wav", "BV2"), audio("冰脉轴", "unknown.wav", "BV3")],
        ))
        cards = self.rows("product_versions")
        self.assertEqual(len(cards), 2)
        for c in cards:
            paths = [clip["path"] for clip in json.loads(c["audio_clips_json"])]
            self.assertEqual(paths, ["blue.wav"] if "冰川蓝" in c["variant_label"] else [])

    def test_exact_price_and_units(self):
        for field, value, unit, low, high in [
            ("售价", "0.29", "元", 29, 29), ("价格", "419~529", "元", 41900, 52900),
            ("售价", "199起售", "", 19900, None), ("价格", "199", "起", 19900, None),
            ("重量", "1.25kg", "", 1250, 1250), ("整机重量", "1.3", "千克", 1300, 1300),
            ("重量", "2.3", "斤", 1150, 1150), ("前端高度", "2.05", "cm", 20.5, 20.5),
            ("前高", "19到20", "毫米", 19, 20), ("触发力度", "45", "克", 45, 45),
        ]:
            with self.subTest(value=value, unit=unit):
                row = self.normalizer.attribute(field, value, unit)
                self.assertEqual((row["value_norm_num"], row["value_norm_num_max"]), (low, high))
                if field in ("价格", "售价"):
                    self.assertIsInstance(row["value_norm_num"], int)

    def test_auditable_asr_and_long_tail(self):
        for field, value, key, cleaned in [
            ("配列", "七五", "layout_pct", 75), ("成品重量", "两千克", "weight_g", 2000),
            ("键帽", "双色PPT原厂高度", "keycap_material", "pbt"),
            ("配色", "杨极黑", "color_family", "阳极黑"), ("结构", "干湿特", "mount_structure", "gasket"),
        ]:
            with self.subTest(field=field):
                row = self.normalizer.attribute(field, value)
                self.assertEqual((row["canonical_key"], row["value_raw"], row["asr_corrected"]),
                                 (key, value, 1))
                self.assertIn(cleaned, (row["value_norm_num"], row["value_norm_str"]))
        for field, value, unit in [("表面工序", "杨极黑", ""), ("外壳", "纯金", ""),
                                   ("价格", "149", "美元"), ("价格", "贵40块钱", ""),
                                   ("压力", "合适", ""), ("售价", "2", "元/颗")]:
            row = self.normalizer.attribute(field, value, unit)
            self.assertEqual((row["attr_tier"], row["canonical_key"], row["raw_key"],
                              row["value_raw"], row["asr_corrected"]),
                             ("long_tail_raw", None, field, value, 0))

    def test_base_card_conflicting_evidence_and_unknown_fields(self):
        self.ingest(product(shared_specs={
            "电池": [spec("电池", "4000", "mAh"), spec("电池", "8000", "mAh", "BV2")],
            "重量": [spec("重量", "很轻")], "热插拔": [spec("热插拔", "不支持")],
        }))
        card, = self.rows("product_versions")
        self.assertEqual((card["version_id"], card["variant_label"], card["price_basis"]),
                         ("KM0001__base", "基础记录（待细分轴体）", "unknown"))
        self.assertEqual(json.loads(card["raw_variant_keys_json"]), [])
        self.assertEqual(len(KEYBOARD_SCHEMA), 24)
        self.assertEqual(set(json.loads(card["unknown_core_fields_json"])),
                         set(KEYBOARD_SCHEMA) - {"battery_mah", "hotswap"})
        batteries = [a for a in self.rows("version_attributes") if a["canonical_key"] == "battery_mah"]
        self.assertEqual([(a["source_bvid"], a["source_quote"], a["value_norm_num"]) for a in batteries],
                         [("BV1", "电池原话4000", 4000), ("BV2", "电池原话8000", 8000)])
        self.assertTrue(all("1.25" in a["source_ts"] for a in batteries))

    def test_competitor_gate_before_fanout_and_duplicate_quotes(self):
        noise = dict(category="competitor_or_noise", source_id="BV1", is_competitor=False,
                     summary="污染摘要", quote="竞品原句")
        good = dict(category="structure_and_materials", source_id="BV1",
                    summary="可拆外壳", quote="可拆原文")
        report = self.ingest(product(
            block("甲轴", spec("手感", "轻柔")), block("乙轴", spec("手感", "清脆")),
            classified_segments={"competitor_or_noise": [noise],
                                 "structure_and_materials": [good, dict(noise, summary="污染二")]},
            pros=[dict(source_id="BV1", point="污染摘要", quote="竞品原句")],
            cons=[dict(point="容易积灰", quote="积灰原文")],
        ))
        self.assertEqual(report["dropped_competitor_or_noise"], 2)
        for row in self.rows("version_narratives") + self.rows("version_search_docs"):
            self.assertNotRegex(str(dict(row)), "污染|竞品原句")
        for doc in self.rows("version_search_docs"):
            self.assertIn("可拆外壳", doc["doc_full_text"])
            self.assertIn("容易积灰", doc["doc_full_text"])

    def test_mouse_uses_the_same_tables_and_schema_driven_normalizer(self):
        register_schema(self.db, "mouse", {
            "dpi_max": Field("最高分辨率", "number", "dpi", aliases=("最高DPI",)),
            "weight_g": Field("重量", "number", "g"),
            "grip_style": Field("握法", "enum", enum_values=("趴握", "抓握")),
        })
        mouse = Normalizer(self.db, "mouse")
        model = dict(model_id="M", category="mouse", brand="品牌", model_name="型号", aliases=["M1"],
                     data_tier="experimental_v3", source_video_count=0, updated_at="2026-01-01")
        save_model(self.db, model)
        attributes = []
        for field, value in [("最高DPI", "26000"), ("重量", "0.055kg"), ("握法", "趴握")]:
            attr = mouse.attribute(field, value)
            attributes.append(dict(attr, inherited_from_model=0, source_bvid=None,
                                   source_ts=None, source_quote=None))
        save_version(self.db, model, mouse.fields, version_id="M__base", label="基础", attributes=attributes,
                     narratives=[], raw_keys=[], clips=[])
        self.assertEqual(self.rows("product_versions")[0]["unknown_core_fields_json"], "[]")
        self.assertIn("dpi_max", self.rows("version_search_docs")[0]["doc_structured_text"])
        self.assertEqual({a["canonical_key"]: a["value_norm_num"] or a["value_norm_str"]
                          for a in self.rows("version_attributes")},
                         {"dpi_max": 26000, "weight_g": 55, "grip_style": "趴握"})
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_build_filters_empty_switch_and_sources_only_and_preserves_existing_on_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "products"
            source.mkdir()
            output = Path(tmp) / "result.db"
            for i, data in enumerate([
                product(shared_specs={"重量": [spec("重量", "1kg")]}),
                product(classified_segments={"competitor_or_noise": []}),
                dict(product(pros=[{"point": "轴体"}]), category="轴体"),
                dict(product(clips_by_variant=[audio("红轴", "a.wav")]), product_id="KM0002"),
            ]):
                (source / f"{i}.json").write_text(json.dumps(data), encoding="utf-8")
            for _ in range(2):
                report = build_catalog(source, output)
                self.assertEqual((report["models"], report["versions"]), (2, 2))
                self.assertEqual(report["coverage"]["weight_g"], {"models": 1, "versions": 1})
                self.assertEqual(report["coverage"]["quiet_flag"], {"models": 0, "versions": 0})
            before = output.read_bytes()
            (source / "bad.json").write_text("{", encoding="utf-8")
            with self.assertRaises(ValueError):
                build_catalog(source, output)
            self.assertEqual(output.read_bytes(), before)
            for forbidden in (source / "test.db", Path(tmp) / "sample.db"):
                with self.assertRaises(ValueError):
                    build_catalog(source, forbidden)
                self.assertFalse(forbidden.exists())


if __name__ == "__main__":
    unittest.main()
