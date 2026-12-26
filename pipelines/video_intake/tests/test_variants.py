"""多轴、多配色线索不等于已核验商品版本。"""
import unittest

from pipelines.video_intake.catalog import load_catalog
from pipelines.video_intake.schemas import Candidate, Product
from pipelines.video_intake.variants import VariantExtractor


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
