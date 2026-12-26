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

    def test_piano_switch_alias_is_not_piano_noise(self):
        for title in ("Akko 钢琴轴 评测", "Akko V3 Piano Pro 钢琴轴 评测"):
            self.assertIsNotNone(self.match("KM0907", title), title)
        for title in ("Rainy75 钢琴演奏", "Rainy75 电钢琴"):
            self.assertIsNone(self.match("KM0001", title), title)

    def test_title_noise_and_image_only_notes(self):
        for noise in ("直播回放", "鼠标垫", "笔记本维修", "钢琴", "游戏实况", "壁纸", "电竞比赛", "抽奖结果", "键帽展示"):
            self.assertIsNone(self.match("KM0001", f"Rainy75 {noise}"), noise)
        self.assertIsNone(self.match("KM0001", "Rainy75 拆解", is_video=False))
