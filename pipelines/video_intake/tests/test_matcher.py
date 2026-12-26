"""以真实商品行检查兄弟型号排除和分类。"""
import unittest

from pipelines.video_intake.catalog import load_catalog
from pipelines.video_intake.matcher import Matcher
from pipelines.video_intake.schemas import Candidate, Product


class MatcherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        products = load_catalog()
        cls.products = {p.product_id: p for p in products}
        cls.matcher = Matcher(products)

    @staticmethod
    def candidate(title, seconds=100, **kwargs):
        return Candidate("xiaohongshu", "xhs_123", "https://www.xiaohongshu.com/explore/123",
                         title, duration_sec=seconds, **kwargs)

    def match(self, pid, title, *args, **kwargs):
        return self.matcher.match(self.products[pid], self.candidate(title, *args, **kwargs))

    def test_short_codes_require_brand_in_public_evidence(self):
        for model in ("F108", "F75", "K75", "G87", "V75", "A87", "R75", "X75",
                      "AK980", "LT84", "Hi75", "HD088F", "QK75N", "68", "68HE", "B1X"):
            p = Product("KM1001", "键盘", "星河 (Orbit)", model)
            matcher = Matcher([p])
            with self.subTest(model=model):
                self.assertIsNone(matcher.match(p, self.candidate(model + " 评测", matched_query="星河")))
                for kwargs in ({"description": "星河"}, {"tags": ["ORBIT"]},
                               {"chapters": [{"title": "星河", "start_sec": 0, "end_sec": 1}]}):
                    self.assertIsNotNone(matcher.match(p, self.candidate(model + " 评测", **kwargs)))
        self.assertIsNone(self.match("KM0456", "QK75N 体验一下提点小建议"))
        self.assertIsNone(self.match("KM0757", "Rainbow HD088F 评测"))
        self.assertIsNotNone(self.match("KM0456", "QK75N 开箱", tags=["Qwerty Keys"]))

    def test_wrong_title_brand_overrides_tags_for_single_product(self):
        for title in ("中端量产机械键盘代表IKBC F108简单开箱评测",
                      "变废为宝，50元翻新一把市售400的机械键盘。IKBC F108樱桃青轴",
                      "【老鸭代组】黑铁牛F108 高特水蜜桃 CSA键帽"):
            self.assertIsNone(self.match("KM0034", title))
            self.assertIsNone(self.match("KM0034", title, tags=["狼蛛", "F108"]))
        for brand in ("IKBC", "Keychron", "Cherry", "Logitech", "Razer", "VGN", "ATK",
                      "Wooting", "联想", "雷蛇", "达尔优"):
            with self.subTest(brand=brand):
                self.assertIsNone(self.match("KM0034", brand + " F108 评测", tags=["AULA"]))
                self.assertIsNone(self.match("KM0001", brand + " Rainy75 评测", description="WOBKEY"))
        for title in ("狼蛛F108 打字音", "AULA F108 评测", "ＡＵＬＡＦ１０８ 开箱",
                      "狼蛛 F108 樱桃青轴 打字音", "狼蛛 F108 对比 IKBC F108"):
            self.assertIsNotNone(self.match("KM0034", title), title)
        self.assertIsNone(self.match("KM0949", "高特 磁玉轴 评测", tags=["佳达隆"]))
        for title in ("Wooting 60 HE 佳达隆磁玉轴 sound test", "Wooting 60 HE 磁玉轴 sound test",
                      "ATK RS7 RGB磁玉轴限定紫上手体验"):
            self.assertIsNotNone(self.match("KM0949", title), title)

    def test_repair_modification_and_configuration_noise(self):
        for pid, title in (("KM0001", "rainy75(雨75）铝坨坨键盘静电击穿如何解决？"),
                           ("KM0125", "HI75灯光音乐律动设置展示"),
                           ("KM0034", "解决续航焦虑！狼蛛F108加装电池教程来了"),
                           ("KM0034", "狼蛛F108 电池改装教程"),
                           ("KM0949", "磁轴更换磁玉轴教程"),
                           ("KM0119", "狼途lt84改造教程（含拆解）"),
                           ("KM0042", "黑爵ak980如何设置diy小屏幕")):
            self.assertIsNone(self.match(pid, title, tags=[self.products[pid].brand_aliases[0]]), title)
        for noise in ("维修", "翻新", "故障", "改电池", "换轴教程", "更换机械轴教程",
                      "驱动设置", "固件升级教程", "灯光音乐律动", "律动展示", "音乐律动", "灯光展示",
                      "RGB灯效演示", "灯光设置教程", "更换一套全新佳达隆磁玉静音键盘轴教程",
                      "自研驱动教程", "修改键盘映射", "拆修", "键盘使用教程"):
            self.assertIsNone(self.match("KM0001", "Rainy75 " + noise), noise)
        for valid in ("开箱", "拆解", "延迟测试", "驱动体验评测", "打字音",
                      "超详细评测，打字音拆解，电池改装，看这一个视频就够了",
                      "拆解/改装/详细评测", "组装教程", "开箱评测+灯光展示", "升级8000毫安 颜值提升【键盘开箱】"):
            self.assertIsNotNone(self.match("KM0001", "Rainy75 " + valid), valid)

    def test_sibling_containment_and_distinct_suffixes(self):
        for pid, title, rejects in (
            ("KM0029", "狼蛛 F75 Pro", ["狼蛛 F75", "狼蛛 F87 Pro", "AULA F 87-Pro"]),
            ("KM0028", "狼蛛 F75", ["狼蛛 F75 Pro", "AULA F75Pro", "狼蛛 F750"]),
            ("KM0008", "VGN N75 V2", ["VGN N75", "VGN N75 Pro", "VGN N75 V20"]),
            ("KM0508", "KBDFans Odin V2", ["KBDFans Odin75", "KBDFans Odin 75", "Odin R2"]),
        ):
            with self.subTest(pid=pid):
                self.assertIsNotNone(self.match(pid, title + " 评测"))
                for wrong in rejects:
                    self.assertIsNone(self.match(pid, wrong + " 评测"), wrong)
        # 同品牌错误标题不能靠简介里提及目标型号挽回。
        self.assertIsNone(self.match("KM0028", "AULA F75 Pro", description="上一代 F75"))

    def test_siblings_derive_from_arbitrary_catalog_aliases(self):
        a = Product("KM1001", "键盘", "星河（Orbit）", "T50")
        b = Product("KM1002", "键盘", "Orbit", "T50 Max")
        matcher = Matcher([a, b])
        candidate = self.candidate("星河 T-50 Max 评测")
        self.assertIsNone(matcher.match(a, candidate))
        self.assertIsNotNone(matcher.match(b, candidate))

    def test_same_brand_keyboard_and_switch_are_not_versions_of_each_other(self):
        for pid in ("KM0125", "KM0904"):
            self.assertEqual(self.match(pid, "LEOBOG Hi75 冰魄轴 打字音").video_type, "typing")
        self.assertIsNone(self.match("KM0125", "LEOBOG Hi75C 冰魄轴 打字音"))
        self.assertIsNone(self.match("KM0904", "LEOBOG Hi75 收割者轴 打字音"))

    def test_magnetic_jade_distinguishes_catalog_variants_in_both_languages(self):
        for suffix in ("Pro", "MAX", "Gaming"):
            for model in ("磁玉", "磁玉轴", "Magnetic Jade"):
                with self.subTest(model=model, suffix=suffix):
                    title = f"佳达隆 {model} {suffix} 打字音"
                    self.assertIsNone(self.match("KM0949", title, description="上一版磁玉轴"))
                    self.assertIsNone(self.match("KM0949", title + " 横评"))
                    self.assertIsNotNone(self.match("KM0950", title))
                    self.assertTrue(self.match("KM0949", title + " 对比磁玉轴").is_compilation)

    def test_silent_jade_word_order_beats_base_tags(self):
        self.assertIsNone(self.match("KM0949", "佳达隆小磁玉轴", tags=["磁玉轴"]))
        self.assertIsNone(self.match("KM0949", "RGB静音磁玉轴", tags=["磁玉轴"]))
        for model in ("静音磁玉轴", "磁玉静音轴", "Silent Jade", "Jade Silent",
                      "Silent Magnetic Jade", "Magnetic Jade Silent", "Magnetic Silent Jade"):
            with self.subTest(model=model):
                title = f"佳达隆 {model} 打字音"
                self.assertIsNotNone(self.match("KM0951", title))
                self.assertIsNone(self.match("KM0949", title, tags=["磁玉轴"]))
                self.assertIsNone(self.match("KM0949", title + " 横评", tags=["Magnetic Jade"]))
                self.assertTrue(self.match("KM0949", title + " 对比磁玉轴").is_compilation)

    def test_explicit_version_suffix_cannot_be_rescued_by_base_tag(self):
        for pid, base, variant in (
            ("KM0001", "Rainy75", "Rainy75 HE"), ("KM0001", "Rainy75", "Rainy75HE"),
            ("KM0001", "Rainy75", "Rainy75 RT"),
            ("KM0034", "F108", "F108-Pro"), ("KM0042", "AK980", "AK980 MAX"),
            ("KM0119", "LT84", "LT84 Pro"), ("KM0031", "F87 Pro", "F87 Pro V2"),
        ):
            with self.subTest(variant=variant):
                self.assertIsNone(self.match(pid, variant + " 评测", tags=[base]))
                self.assertIsNone(self.match(pid, variant + " 横评"))
                brand = self.products[pid].brand_aliases[0]
                self.assertTrue(self.match(pid, f"{brand} {variant} 对比 {base}").is_compilation)
        self.assertIsNotNone(self.match("KM0001", "Rainy75 Hello World 打字音"))
        self.assertIsNotNone(self.match("KM0001", "Rainy75 professional review"))
        self.assertIsNotNone(self.match("KM0031", "狼蛛 F87 Pro 评测"))

    def test_odin_layout_and_bilingual_titles_keep_the_version(self):
        card = self.match("KM0508", "98 配列装机", description="键盘套件：KBDFans Odin98 V2\n轴体：线性轴")
        self.assertIsNotNone(card)
        for name in ("奥丁98 V2", "奧丁98 V2"):
            self.assertIsNotNone(self.match("KM0508", f"【鍵盤好貴】{name} KBDFANS 組裝"))
            self.assertIsNone(self.match("KM0508", f"【鍵盤好貴】{name} 組裝"))
        for title in ("Odin98 V2", "KBDFans Odin98", "KBDFans Odin98 R2", "KBDFans Odin 奥丁75",
                      "KBDFans Odin(奥丁)R2", "KBDFans Odin98\nV2 轴体"):
            self.assertIsNone(self.match("KM0508", title))
        for title in ("Odin 奥丁75 键盘打字音", "KBDFANS ODIN奥丁75"):
            self.assertIsNotNone(self.match("KM0507", title))
        self.assertIsNone(self.match("KM0507", "KBDFans Odin98 V2"))

    def test_compact_touch_short_name_requires_brand(self):
        for brand in ("怒喵", "Angry Miao"):
            self.assertIsNotNone(self.match("KM0515", brand + " Compact Touch 打字音"))
            self.assertIsNotNone(self.match("KM0515", "Compact Touch 评测", tags=[brand]))
        self.assertIsNotNone(self.match("KM0515", "AM Compact Touch 打字音"))
        for label in ("Compact Touch", "Compact", "怒喵 Touch", "Angry Miao Compact Touch Pro"):
            self.assertIsNone(self.match("KM0515", label + " 评测"))

    def test_variant_guard_respects_combined_catalog_rows_and_field_boundaries(self):
        for label in ("Keychron Q1", "Keychron Q1 Pro", "Keychron Q1 Max"):
            self.assertIsNotNone(self.match("KM0255", label + " 评测"))
        self.assertIsNone(self.match("KM0255", "Keychron Q1 HE 评测"))
        self.assertIsNone(self.match("KM0031", "键盘开箱", tags=["F87", "Pro"]))
        self.assertIsNotNone(self.match("KM0001", "键盘开箱", tags=["Rainy75", "Pro"]))

    def test_shared_short_name_needs_full_qualifier_even_in_roundup(self):
        for pid in ("KM0711", "KM0712"):
            self.assertIsNone(self.match(pid, "Apple Magic Keyboard 横评"))
        for pid in ("KM0711", "KM0712", "KM0713"):
            title = f"Apple {self.products[pid].model} 评测"
            self.assertIsNotNone(self.match(pid, title))
            for other in {"KM0711", "KM0712", "KM0713"} - {pid}:
                self.assertIsNone(self.match(other, title))

    def test_normalization_and_ambiguous_brand_guard(self):
        for pid, title in (
            ("KM0001", "rainy75 评测"), ("KM0001", "WOＢKEY Rainy_75"),
            ("KM0507", "KBDFans ODIN 75"), ("KM0507", "Odin-75"),
            ("KM0757", "BOW HD 088F"), ("KM0949", "佳达隆磁玉轴"),
            ("KM0949", "Gateron Magnetic Jade"), ("KM0029", "AULAF75Pro"),
        ):
            with self.subTest(title=title):
                self.assertIsNotNone(self.match(pid, title))
        # F65 也属于 IQUNIX，短同名型号需核对中英品牌。
        self.assertIsNone(self.match("KM0027", "F65 评测"))
        self.assertIsNone(self.match("KM0027", "IQUNIX F65 评测"))
        self.assertIsNotNone(self.match("KM0027", "AULA F65 评测"))
        self.assertIsNotNone(self.match("KM0027", "狼蛛 F65 评测"))

    def test_compilation_requires_independent_model_evidence(self):
        for pid in ("KM0028", "KM0029"):
            for label in ("对比", "横评", "PK", "Vs", "两款", "3把"):
                title = f"狼蛛 F75 {label} F75 Pro"
                self.assertTrue(self.match(pid, title).is_compilation)
        self.assertIsNone(self.match("KM0028", "狼蛛 F75 Pro 与 F87 Pro 横评"))
        self.assertIsNone(self.match("KM0028", "狼蛛键盘全系横评"))
        self.assertTrue(self.match("KM0028", "狼蛛键盘全系横评", chapters=[
            {"title": "F75", "start_sec": 10, "end_sec": 15},
        ]).is_compilation)
        self.assertFalse(self.match("KM0028", "狼蛛 F75 一款键盘的拆解").is_compilation)

    def test_typing_review_and_duration_boundaries(self):
        for label, kind, low, high in (
            ("打字音", "typing", 10, 1200), ("Sound Test", "typing", 10, 1200),
            ("拆解评测与打字音", "review", 30, 2700), ("开箱", "review", 30, 2700),
        ):
            with self.subTest(label=label):
                title = "Rainy75 " + label
                for seconds in (0, low, high):
                    self.assertEqual(self.match("KM0001", title, seconds).video_type, kind)
                for seconds in (low - 0.1, high + 0.1):
                    self.assertIsNone(self.match("KM0001", title, seconds))

    def test_switch_listening_and_detailed_review(self):
        cases = (
            ("【轴体详评】LEOBOG冰魄轴，打字音", "review"),
            ("「试轴体验」段落轴 LEOBOG 冰魄轴体", "typing"),
            ("「试轴体验 01」段落轴 LEOBOG 冰魄轴体验", "typing"),
            ("冰魄轴实际体验与打字音", "review"),
            ("冰魄轴试轴体验与拆解", "review"),
            ("冰魄轴开箱、试轴体验", "review"),
            ("冰魄轴试轴体验评测", "review"),
        )
        for title, kind in cases:
            with self.subTest(title=title):
                self.assertEqual(self.match("KM0904", title).video_type, kind)

    def test_sound_check_is_a_typing_sample_unless_a_review_is_explicit(self):
        for label in ("Sound Check", "Soundcheck", "Sound-Test"):
            with self.subTest(label=label):
                title = "F99 Pro " + label
                self.assertEqual(self.match("KM0033", title, 14).video_type, "typing")
                self.assertEqual(self.match("KM0033", title + " 评测").video_type, "review")

    def test_sound_title_needs_explicit_typing_tag_without_review_evidence(self):
        title = "Hi75+冰魄轴，声音真的好听"
        self.assertEqual(self.match("KM0904", title, 15, tags=["打字音"]).video_type, "typing")
        self.assertEqual(self.match("KM0904", title, tags=["键盘"]).video_type, "review")
        self.assertEqual(self.match("KM0904", "冰魄轴", tags=["打字音"]).video_type, "review")
        for text, tags in ((title + "开箱", ["打字音"]), (title, ["打字音", "轴体评测"])):
            self.assertEqual(self.match("KM0904", text, tags=tags).video_type, "review")

    def test_switch_audio_comparison_for_one_keyboard_is_typing(self):
        for pid, title in (("KM0034", "狼蛛F108的不同轴体声音对比 等你来感受！"),
                           ("KM0031", "狼蛛F87pro不同轴体声音对比 | 海棠轴/冰羽轴/流星轴"),
                           ("KM0031", "狼蛛F87pro轴体声音视频"),
                           ("KM0042", "沉浸式码字 | 黑爵AK980 | 进来听键盘")):
            with self.subTest(title=title):
                hit = self.match(pid, title)
                self.assertEqual(hit.video_type, "typing")
                self.assertFalse(hit.is_compilation)
                self.assertEqual(self.match(pid, title + " 详细评测").video_type, "review")
        self.assertTrue(self.match("KM0034", "狼蛛 F108 与 F108 Pro 横评 轴体声音对比").is_compilation)

    def test_supplementary_typing_in_long_form_review(self):
        for pid, title in (
            ("KM0001", "【附打字音】Rainy75丨三大优点丨四大缺点丨看完再买"),
            ("KM0119", "「还是三模吧」狼途LT84单模版（含 定制金轴/高特水蜜桃轴 打字音）"),
            ("KM0031", "狼蛛 F87 Pro 优缺点分析，内附打字音"),
        ):
            self.assertEqual(self.match(pid, title).video_type, "review")
        self.assertEqual(self.match("KM0001", "Rainy75 打字音（含空格键）").video_type, "typing")

    def test_enumerated_switch_names_mark_compilation(self):
        self.assertFalse(self.match("KM0119", "狼途 LT84（搭配 青轴/茶轴 打字音）").is_compilation)
        for title in ("冰魄轴，冰晶轴，灰木轴，青轴，茶轴", "LEOBOG 冰魄轴、收割者轴 打字音",
                      "冰魄轴 冰晶轴 打字音", "冰魄轴|冰晶轴|青轴"):
            self.assertTrue(self.match("KM0904", title).is_compilation)
        for title in ("冰魄轴，冰魄轴 打字音", "段落轴，冰魄轴", "冰魄轴，轴体评测",
                      "LEOBOG 冰魄轴 提前段落轴 性价比之选"):
            self.assertFalse(self.match("KM0904", title).is_compilation)

    def test_piano_switch_alias_is_not_piano_noise(self):
        for title in ("Akko 钢琴轴 评测", "Akko V3 Piano Pro 钢琴轴 评测"):
            self.assertIsNotNone(self.match("KM0907", title), title)
        for title in ("Rainy75 钢琴演奏", "Rainy75 电钢琴"):
            self.assertIsNone(self.match("KM0001", title), title)

    def test_title_noise_and_image_only_notes(self):
        for noise in ("直播回放", "鼠标垫", "笔记本维修", "钢琴", "游戏实况", "壁纸", "电竞比赛", "抽奖结果", "键帽展示"):
            self.assertIsNone(self.match("KM0001", f"Rainy75 {noise}"), noise)
        self.assertIsNone(self.match("KM0001", "Rainy75 拆解", is_video=False))
