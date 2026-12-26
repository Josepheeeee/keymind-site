"""多轴、多配色线索不等于已核验商品版本。"""
import unittest

from pipelines.video_intake.catalog import load_catalog
from pipelines.video_intake.schemas import Candidate, Product
from pipelines.video_intake.variants import (
    VariantExtractor, extract_host_board_hint, extract_switches_from_text, is_known_switch,
    normalize_switch_name,
)


class VariantTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.extractor = VariantExtractor(load_catalog())

    def hints(self, title, **fields):
        return self.extractor.extract(Candidate("bilibili", "BV1", "url", title, **fields))

    def test_order_multi_source_and_normalized_versions(self):
        self.assertEqual(self.hints(
            "Rainy75 秘银 雪顶芒芒轴、灰木轴v4", description="阳极黑 搭载灰木V4轴",
            tags=["雪顶芒芒轴", "灰木轴 Ｖ３", "幽暗风暴"],
            pinned_comment="TTC烈焰紫轴V2 + 海车轴 Pro，奶酪白、秘银"),
            (["雪顶芒芒轴", "灰木轴 V4", "灰木轴 V3", "烈焰紫轴 V2", "海车轴 Pro"],
             ["秘银", "阳极黑", "幽暗风暴", "奶酪白"]))

    def test_catalog_bare_names_and_versions_are_not_limited_to_chinese_axis_regex(self):
        switches, _ = self.hints("HMX Xinhai / 灰木v4 / Magnetic Jade / 油王 / MX Red")
        self.assertEqual(len(switches), 5)
        self.assertIn("灰木轴 V4", switches)
        products = iter([Product("KM0001", "轴体", "TEST", "Fluffy Moon / 云朵"),
                         Product("KM0002", "键盘", "TEST", "Rainy75")])
        self.assertEqual(VariantExtractor(products).extract(
            Candidate("bilibili", "BV1", "url", "Rainy75 fluffy MOON，云朵")),
            (["Fluffy Moon", "云朵"], []))

    def test_brand_model_and_action_are_not_part_of_switch_name(self):
        self.assertEqual(self.hints(
            "狼途LT84红轴，黑爵AK980青云轴，佳达隆磁玉轴，厚润KTT酒红轴",
            description="大键云母轴，换水蜜桃静音磁轴，高特水蜜桃轴，qk01轴"),
            (["红轴", "青云轴", "磁玉轴", "酒红轴", "云母轴", "水蜜桃静音磁轴", "水蜜桃轴", "qk01轴"], []))

    def test_exclude_generic_descriptions_parts_actions_and_fragmentary_aliases(self):
        self.assertEqual(self.hints(
            "机械轴/磁轴/光轴/线性轴/段落轴/静音轴/卫星轴/热插拔轴/换轴/试轴/润轴/矮轴/轴体",
            description="樱桃螺丝卫星轴，多款静音轴，以后会在雨上更多轴，不管什么轴，键盘轴体，PORON轴下垫",
            tags=["试轴体验", "黑", "V2", "45g", "Black", "Blue", "三代", "线性", "茶段落"]),
            ([], []))

    def test_color_tokens_do_not_turn_switch_names_into_keyboard_colors(self):
        colors = "阳极银 阳极黑 电泳白 奶酪白 奶油黄 浅光星辰 幽暗风暴 宇航员 复古白 冰川蓝 黑透 白透 暖银 限定紫 粉色 墨绿"
        self.assertEqual(self.hints(colors), ([], colors.split()))
        self.assertEqual(self.hints("高特奶油黄轴Max，云朵轴plus"), (["奶油黄轴 Max", "云朵轴 Plus"], []))

    def test_multi_color_switch_pairs_from_pilot_description(self):
        self.assertEqual(self.hints("F108的不同轴体声音对比",
                                    description="【F108】暖白葵金（轻羽轴）/粉白渐变（焦糖拿铁轴）/微尘灰（风灵轴）"),
                         (["轻羽轴", "焦糖拿铁轴", "风灵轴"], ["暖白葵金", "粉白渐变", "微尘灰"]))

    def test_empty_hints_are_allowed(self):
        self.assertEqual(self.hints("F87 Pro 纯打字音"), ([], []))

    def test_conversational_context_does_not_invent_new_switches(self):
        self.assertEqual(self.hints("冰魄轴", pinned_comment="安排一份同款冰魄轴"), (["冰魄轴"], []))
        self.assertEqual(self.hints("磁玉轴测评及购买建议", tags=["发现《Honey》"],
                                    description="t0缝合轴可以继续用 磁玉轴差点意思再等等其他轴"),
                         (["磁玉轴"], []))
        self.assertEqual(self.hints(
            "F87pro轴体声音视频 | HI75配酒红轴打字音 | 轴体烈焰紫轴V2",
            description="说起磁轴，四款磁轴轴体拆解评测，时间轴，ixpe轴下垫，直接装轴",
            tags=["天花板冰魄轴", "新品冰魄轴", "这颗轴", "麻将音磁玉轴", "网红轴"]),
            (["酒红轴", "烈焰紫轴 V2", "冰魄轴", "磁玉轴"], []))

    def test_specific_catalog_names_occupy_the_whole_span(self):
        self.assertEqual(self.hints("雨75 MZ外设Y3轴 打字音", tags=["Y3轴"]), (["Y3轴"], []))
        self.assertEqual(self.hints("BOX 白轴 V2、G Pro 3.0 红轴、BCP轴、bcp轴"),
                         (["BOX 白轴 V2", "G Pro 3.0 红轴", "BCP轴"], []))


class AnchorTextTests(unittest.TestCase):
    def test_unknown_chinese_switches_catalog_aliases_and_mixed_cards(self):
        self.assertEqual(extract_switches_from_text("试打：海棠轴/冰羽轴、流星轴，再听海棠轴"),
                         ["海棠轴", "冰羽轴", "流星轴"])
        self.assertEqual(extract_switches_from_text("轻羽轴和焦糖拿铁轴与风灵轴"),
                         ["轻羽轴", "焦糖拿铁轴", "风灵轴"])
        self.assertEqual(extract_switches_from_text("Magnetic Jade + 佳达隆磁玉轴 / MX Red"),
                         ["磁玉轴", "红轴"])
        self.assertEqual(extract_switches_from_text("海棠轴 / 另外冰羽轴", ["海棠轴"]),
                         ["海棠轴", "冰羽轴"])

    def test_versioned_hints_keep_both_versions_and_do_not_match_substrings(self):
        self.assertEqual(extract_switches_from_text("接下来试听灰木轴Ｖ４和灰木V3轴", ["灰木轴 V3"]),
                         ["灰木轴 V4", "灰木轴 V3"])
        self.assertEqual(extract_switches_from_text("酒红轴、小磁玉轴、静音红轴", ["红轴", "磁玉轴"]),
                         ["酒红轴", "小磁玉轴", "静音红轴"])
        self.assertEqual(extract_switches_from_text("接下来是海棠 轴打字音", ["海棠轴", "流星轴"]),
                         ["海棠轴"])
        self.assertEqual(extract_switches_from_text("先来听海棠轴的声音", ["海棠轴", "流星轴"]),
                         ["海棠轴"])
        self.assertEqual(extract_switches_from_text("Silent Moon / 冰羽轴", ["Silent Moon", "冰羽轴"]),
                         ["Silent Moon", "冰羽轴"])
        self.assertEqual(extract_switches_from_text("焦糖拿铁V2、焦糖拿铁轴、焦糖拿铁v2轴"),
                         ["焦糖拿铁轴 V2", "焦糖拿铁轴"])
        self.assertEqual(extract_switches_from_text("雪顶茫茫轴迷雾版", ["雪顶茫茫轴迷雾版"]),
                         ["雪顶茫茫轴迷雾版"])

    def test_pilot_switch_names_survive_generic_stems_and_joiners(self):
        names = ["水蜜桃静音磁轴", "轻与轴", "y3x轴", "类浆果缝合轴"]
        self.assertEqual(extract_switches_from_text("水蜜桃静音磁轴"), [names[0]])
        self.assertEqual(extract_switches_from_text(" / ".join(names).upper(), names), names)
        self.assertEqual(extract_switches_from_text("搭载的是一个高特水蜜桃轴"), ["水蜜桃轴"])

    def test_free_text_ignores_generic_switches_parts_and_spoken_fillers(self):
        self.assertEqual(extract_switches_from_text("轴体、机械轴、静音轴、段落轴、试轴、磁轴、时间轴"), [])
        self.assertEqual(extract_switches_from_text("两个备用轴和五角轴 这颗轴 IXPE轴下垫 这里有轻微漏轴"), [])
        self.assertEqual(extract_switches_from_text(""), [])

    def test_normalized_structured_names_preserve_unknown_edition_names(self):
        for name, expected in (("灰木轴V4", "灰木轴 V4"), ("灰木v4", "灰木轴 V4"),
                               ("TTC烈焰紫轴V2", "烈焰紫轴 V2"), ("高特水蜜桃轴", "水蜜桃轴"),
                               ("雪顶可可", "雪顶可可"), ("雪顶茫茫轴迷雾版", "雪顶茫茫轴迷雾版"),
                               ("Magnetic Jade", "磁玉轴"), ("", ""), ("未知", ""), ("未标明轴体", ""),
                               ("机械轴", ""), ("磁轴", ""), ("焦糖拿铁V2", "焦糖拿铁轴 V2")):
            with self.subTest(name=name):
                self.assertEqual(normalize_switch_name(name), expected)

    def test_catalog_evidence_is_distinct_from_a_plausible_free_text_name(self):
        for name in ("灰木轴 V4", "烈焰紫轴 V2", "磁玉轴", "Magnetic Jade", "油王"):
            self.assertTrue(is_known_switch(name), name)
        for name in ("", "瓷玉轴", "四个备用轴", "天青水色轴"):
            self.assertFalse(is_known_switch(name), name)

    def test_catalog_names_ending_in_generic_descriptors_are_still_specific(self):
        for name in ("磁玉静音轴", "孤岛静音轴", "幻影矮轴", "蓝光轴", "虾静音段落轴"):
            self.assertEqual(normalize_switch_name(name), name)
            self.assertEqual(extract_switches_from_text(name), [name])


class HostBoardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_catalog()

    def host(self, title="冰魄轴试听", **kwargs):
        return extract_host_board_hint(Candidate("bilibili", "BV1", "url", title, **kwargs), self.catalog)

    def test_pilot_hosts_across_title_description_and_tags(self):
        self.assertEqual(self.host("hi75+冰魄轴"), "Hi75")
        self.assertEqual(self.host(description="套件：kk64"), "KK64")
        self.assertEqual(self.host(tags=["狼蛛F81", "冰魄轴"]), "狼蛛 F81")
        self.assertEqual(self.host(tags=["F81"]), "F81")
        self.assertEqual(self.host("ATK RS7 RGB磁玉轴限定紫上手体验"), "ATK RS7")
        self.assertEqual(self.host("Wooting 60HE 磁玉轴", description="case: Tofu Redux"), "Wooting 60 HE")

    def test_longest_keyboard_model_and_no_guessing_from_brand_or_version(self):
        self.assertEqual(self.host("LEOBOG Hi75C 冰魄轴"), "Hi75C")
        self.assertEqual(self.host("WOBKEY Rainy75 冰魄轴"), "Rainy 75")
        self.assertEqual(self.host("Tofu Redux + 冰魄轴"), "Tofu Redux")
        self.assertEqual(self.host("Wooting 60HE V2 磁玉轴"), "Wooting 60HE V2")
        self.assertIsNone(self.host("Wooting 磁玉轴 V2", tags=["LEOBOG", "磁玉轴"]))
        self.assertIsNone(self.host("KK6400 XHi75S 冰魄轴"))
        self.assertIsNone(self.host("Hi75 和 KK64 对比", tags=["Hi75"]))

    def test_shared_model_numbers_do_not_merge_distinct_keyboard_brands(self):
        self.assertEqual(self.host("VGN V75 冰魄轴"), "VGN V75")
        self.assertEqual(self.host("前行者 V75 冰魄轴"), "前行者 V75")
        self.assertIsNone(self.host("V75 冰魄轴"))
