"""使用临时原料、合成凭据和模拟 HTTP，离线核对提取及扣费边界。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from pipelines.video_intake.asr import format_srt
from pipelines.video_intake.config import IntakeConfig
from pipelines.video_intake.extractor import CATEGORIES, Extractor, ground_and_validate, readiness
from pipelines.video_intake.schemas import Product


QUOTE = "这款支持全键热插拔"
STAMP = dict(start_sec=0, end_sec=1.2, quote=QUOTE)
SPEC = dict(STAMP, field="热插拔", value="支持", unit="", condition="")
VARIANT = dict(STAMP, field="配色", value="蓝色", unit="", switch_name="青轴",
               color_name="蓝色", sound_impression="", price_clue="", quote="蓝色搭配青轴")
POINT = dict(STAMP, point="方便更换轴体")
SEGMENT = dict(STAMP, category="structure_and_materials", summary="热插拔设计", is_competitor=False)


def output(**changes):
    return dict(dict(classified_segments=[SEGMENT], shared_specs=[SPEC], variant_specs=[VARIANT],
                     pros=[POINT], cons=[]), **changes)


def reply(content=None):
    if content is None:
        content = json.dumps(output(), ensure_ascii=False)
    return BytesIO(json.dumps({
        "usage": {"prompt_tokens": 150, "completion_tokens": 80, "prompt_cache_hit_tokens": 50},
        "choices": [{"message": {"content": content}}]}).encode())


class GroundTests(unittest.TestCase):
    def test_domains_shape_bounds_and_extra_fields(self):
        self.assertEqual(len(set(CATEGORIES)), 10)
        segments = [dict(SEGMENT, category=name, extra="禁止写入") for name in CATEGORIES]
        segments += [dict(SEGMENT, category="unknown"), dict(SEGMENT, is_competitor="false"),
                     dict(SEGMENT, start_sec=-1), dict(SEGMENT, start_sec=2),
                     dict(SEGMENT, end_sec=2.01), dict(SEGMENT, start_sec=True),
                     dict(SEGMENT, end_sec=float("nan")), None, {}]
        data = output(classified_segments=segments, cons=[dict(POINT, end_sec=2)])
        result = ground_and_validate(data, QUOTE + "蓝色搭配青轴", 1)
        self.assertEqual([s["category"] for s in result["classified_segments"]], list(CATEGORIES))
        self.assertNotIn("extra", result["classified_segments"][0])
        self.assertEqual(len(result["cons"]), 1)
        self.assertEqual(result["invalid_dropped"], 9)
        with self.assertRaises(ValueError):
            ground_and_validate(output(pros={}), QUOTE, 30)

    def test_every_group_requires_real_quote(self):
        data = output(cons=[POINT])
        for group in data.values():
            group.append(dict(group[0], quote="我随口杜撰了这段内容"))
        result = ground_and_validate(data, "这款，支 持全键热插拔！蓝色搭配青轴", 2)
        self.assertEqual(result["ungrounded_dropped"], 5)
        self.assertTrue(all(len(result[k]) == 1 for k in data))

    def test_normalization_substantial_match_and_fabricated_number(self):
        quotes = ["采用ｐｂｔ键帽", "啊" + QUOTE, "这款键盘内置电池容量为9000毫安时", "！"]
        data = output(pros=[dict(POINT, quote=q) for q in quotes])
        result = ground_and_validate(data, "采用 PBT 键帽。" + QUOTE +
                                     "。这款键盘内置电池容量为4000毫安时。蓝色搭配青轴", 5)
        self.assertEqual([p["quote"] for p in result["pros"]], quotes[:2])
        self.assertEqual(result["ungrounded_dropped"], 2)

    def test_compilation_drops_ambiguous_product(self):
        data = output(shared_specs=[SPEC, dict(SPEC, product_id="KM0001"),
                                    dict(SPEC, product_id="KM9999")])
        result = ground_and_validate(data, QUOTE, 5, ["KM0001", "KM0002"])
        self.assertEqual(result["shared_specs"], [dict(SPEC, product_id="KM0001")])

    def test_switch_cannot_inherit_host_features_or_keyboard_claim_specific_switch(self):
        catalog = {"KM0001": Product("KM0001", "键盘", "品牌", "键盘型号"),
                   "KM0949": Product("KM0949", "轴体", "品牌", "磁玉轴")}
        host = dict(SPEC, field="结构", value="半铝", quote="这把键盘是半铝的")
        key = dict(SPEC, field="轴体", value="灰木轴V4", quote="搭配灰木轴V4")
        switch = dict(SPEC, field="磁铁位置", value="轴心柱内", quote="磁铁在轴心柱内")
        point = dict(POINT, point="大键调校不错", quote="键盘的大键表现优秀")
        text = "。".join(v["quote"] for v in [host, key, switch, point])
        data = output(shared_specs=[host, switch], pros=[point], variant_specs=[], classified_segments=[])
        result = ground_and_validate(data, text, 5, ["KM0949"], catalog)
        self.assertEqual(result["shared_specs"], [switch])
        self.assertEqual(result["pros"], [])
        data["shared_specs"] = [host, key]
        result = ground_and_validate(data, text, 5, ["KM0001"], catalog)
        self.assertEqual(result["shared_specs"], [host])
        self.assertEqual(result["variant_specs"][0]["switch_name"], "灰木轴V4")
        self.assertEqual(result["pros"], [point])

    def test_km0001_quote_must_support_model_level_claim_and_numbers(self):
        bad = [
            dict(SPEC, field="配列", value="75", condition="型号名Rainy 75", quote="一把Rainy75"),
            dict(SPEC, field="顶配电池", value="一块", condition="顶配", quote="顶配的话是一块儿"),
            dict(SPEC, field="键帽材质", value="PBT", condition="作者推测", quote="PPT含量应该很少"),
            dict(SPEC, field="键帽", value="PBT二色", quote="就是普通的这种PPT2色"),
            dict(SPEC, field="默认功能区按键", value="Delete、Home、End", quote="然后他这边是home end"),
            dict(SPEC, field="电池", value=9000, quote="这块电池容量为4000毫安时"),
        ]
        good = [dict(SPEC, field="配列", value=75, quote="七五配列"),
                dict(SPEC, field="行程", value=3.6, quote="行程三点六"),
                dict(SPEC, field="触发压力", value=45, quote="四十五克"),
                dict(SPEC, field="快充", value="5V2A 10W", quote="支持快充五伏二安10瓦"),
                dict(SPEC, field="电池", value="3500", quote="两块三千五百毫安时电池")]
        wrong = dict(VARIANT, field="外壳材料", value="PA12上盖、P66底壳", quote="PA2上盖P66底壳")
        valid = dict(VARIANT, field="底壳", value="PA60", quote="底壳是PA六零")
        rows = bad + good + [wrong, valid]
        data = output(shared_specs=bad+good, variant_specs=[wrong, valid])
        result = ground_and_validate(data, QUOTE + "。".join(r["quote"] for r in rows), 5)
        self.assertEqual(result["shared_specs"], good)
        self.assertEqual(result["variant_specs"], [valid])
        self.assertEqual(result["ungrounded_dropped"], len(bad) + 1)


class ExtractorTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, clear=True))
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.config = IntakeConfig(self.root)
        self.key = ("bilibili", "BV123")
        self.asset = dict(platform=self.key[0], source_id=self.key[1])
        self.catalog = {"KM0001": Product("KM0001", "键盘", "品牌", "型号")}
        self.raw = self.config.asset_dir(*self.key)
        self.raw.mkdir(parents=True)
        self.env = self.root / ".env"
        self.env.write_text("# comment\nKEYMIND_API_KEY='unit-test-canary'\n"
                            "KEYMIND_MODEL_URL = https://example.invalid/v1  # comment\n"
                            'KEYMIND_MODEL="custom-name"\n', encoding="utf-8-sig")
        self.http = self.enterContext(patch("urllib.request.urlopen", side_effect=lambda *a, **k: reply()))
        self.enterContext(patch("pipelines.video_intake.extractor._beijing_now",
                                return_value=datetime(2026, 12, 26, 10)))
        self.prepare()

    def prepare(self, kind="review", source="native_cc", lines=1, text=QUOTE):
        meta = dict(self.asset, title="键盘评测", description="内容描述", pinned_comment="置顶文本",
                    chapters=[{"title": "蓝色搭配青轴", "start_sec": 0, "end_sec": 5}],
                    product_ids=["KM0001"], switch_hints=["青轴"], color_hints=["蓝色"],
                    video_type=kind, duration_sec=20, subtitle=dict(source=source, line_count=lines))
        (self.raw / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        cues = [(i*2, i*2+1.2, text) for i in range(lines)]
        (self.raw / "timeline.srt").write_text(format_srt(cues), encoding="utf-8")

    def extract(self, instance=None):
        return (instance or Extractor(env_path=self.env)).extract(self.config, self.asset, self.catalog)

    def test_dotenv_request_file_and_usage(self):
        self.assertEqual(readiness(self.env), (True, "custom-name"))
        os.environ["KEYMIND_MODEL"] = "deepseek-flash"
        model = Extractor(env_path=self.env)
        result = self.extract(model)
        self.assertEqual(result["status"], "done")
        self.assertEqual(model.calls, 1)
        self.assertEqual((result["prompt_tokens"], result["completion_tokens"]), (150, 80))
        self.assertEqual(result["cost_cny"], 0.000421)
        req = self.http.call_args.args[0]
        self.assertEqual(req.full_url, "https://example.invalid/v1/chat/completions")
        self.assertNotIn("Authorization", req.headers)  # 不随重定向转发
        self.assertTrue(req.has_header("Authorization"))
        body = json.loads(req.data)
        self.assertEqual(body["temperature"], 0)
        self.assertEqual(body["model"], "deepseek-flash")
        self.assertEqual(body["response_format"], {"type": "json_object"})
        for term in ("KM0001", "品牌", "型号", "蓝色搭配青轴", "内容描述", "置顶文本", "[0-1.2]", QUOTE):
            self.assertIn(term, body["messages"][1]["content"])
        path = self.config.specs_dir(*self.key) / "extracted.json"
        self.assertEqual(result, json.loads(path.read_text("utf-8")))
        self.assertEqual(result["variant_specs"], [VARIANT])
        self.assertNotIn("unit-test-canary", repr(model) + path.read_text("utf-8") + repr(body))

    def test_zerocost_skips_and_thresholds(self):
        model = Extractor(env_path=self.env)
        for kind, source, lines, text in [
                ("typing", "none", 0, ""), ("review", "none", 0, ""),
                ("typing", "native_cc", 4, QUOTE*5), ("typing", "native_cc", 5, "短"),
                ("review", "asr_funasr", 4, QUOTE*5), ("review", "asr_funasr", 5, "  "*100 + "短")]:
            with self.subTest(kind=kind, source=source, lines=lines):
                self.prepare(kind, source, lines, text)
                result = self.extract(model)
                self.assertEqual(result["status"], "skipped_typing" if kind == "typing"
                                 else "skipped_short_subtitle")
                self.assertEqual(result["cost_cny"], 0)
        self.http.assert_not_called()
        self.prepare("typing", "native_cc", 5, "字"*16)
        self.assertEqual(self.extract(model)["status"], "done")
        self.prepare("review", "asr_funasr", 5, "字"*16)
        self.assertEqual(self.extract(model)["status"], "done")
        self.prepare("review", "asr_funasr", 5, "字"*15)
        path = self.raw / "timeline.srt"
        path.write_text(path.read_text("utf-8").rstrip() + "另有四字", "utf-8")
        self.assertEqual(self.extract(model)["status"], "skipped_short_subtitle")
        self.assertEqual(model.calls, 2)

    def test_missing_key_and_sensitive_errors(self):
        os.environ["KEYMIND_API_KEY"] = ""
        self.assertEqual(readiness(self.env), (False, "custom-name"))
        self.assertEqual(self.extract()["error_detail"], "missing_key")
        self.http.assert_not_called()
        del os.environ["KEYMIND_API_KEY"]
        self.http.side_effect = HTTPError("https://example.invalid", 401, "unit-test-canary", {}, None)
        logs = StringIO()
        with redirect_stdout(logs), redirect_stderr(logs):
            result = self.extract()
        self.assertEqual(result["error_detail"], "http_401")
        self.assertNotIn("unit-test-canary", logs.getvalue() + repr(result))

    def test_invalid_paid_response_returns_usage_and_no_secret(self):
        for content in ("not JSON", "{}", json.dumps(output(pros=[dict(POINT, point="unit-test-canary")]))):
            self.http.side_effect = [reply(content)]
            result = self.extract()
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["cost_cny"], 0.000421)
            self.assertNotIn("unit-test-canary", repr(result))

    def test_limits_and_per_token_rate_override(self):
        for opts in (dict(max_calls=0), dict(budget_cny=0), dict(budget_cny=0.000001)):
            model = Extractor(env_path=self.env, **opts)
            self.assertEqual(self.extract(model)["status"], "deferred")
            self.assertEqual(model.calls, 0)
        self.http.assert_not_called()
        os.environ["KEYMIND_LLM_OUTPUT_CNY_PER_M"] = "10"
        model = Extractor(env_path=self.env, max_calls=1, budget_cny=1)
        self.assertEqual(self.extract(model)["cost_cny"], 0.000901)
        self.assertEqual(self.extract(model)["error_detail"], "max_calls")
        self.http.assert_called_once()

    def test_concurrent_cap_and_failed_requests_count(self):
        self.http.side_effect = TimeoutError()
        model = Extractor(env_path=self.env, max_calls=3)
        with ThreadPoolExecutor(4) as pool:
            rows = list(pool.map(self.extract, [model] * 10))
        self.assertEqual(model.calls, 3)
        self.assertEqual(self.http.call_count, 3)
        self.assertEqual(sum(r["status"] == "deferred" for r in rows), 7)

    def test_budget_preflight_limits_generation_and_reserves_on_unknown_usage(self):
        model = Extractor(env_path=self.env, budget_cny=0.02)
        self.http.side_effect = [TimeoutError()]
        self.assertEqual(self.extract(model)["error_detail"], "request_failed")
        body = json.loads(self.http.call_args.args[0].data)
        self.assertTrue(512 <= body["max_tokens"] < 8192)
        self.assertEqual(self.extract(model)["error_detail"], "budget_cny")
        self.assertEqual(model.calls, 1)

    def test_budget_releases_excess_reservation_after_usage_and_rejects_invalid_options(self):
        model = Extractor(env_path=self.env, budget_cny=0.02)
        for _ in range(2):
            self.assertEqual(self.extract(model)["status"], "done")
        self.assertEqual(model.calls, 2)
        for opts in (dict(max_calls=-1), dict(budget_cny=float("nan")), dict(budget_cny=-1)):
            with self.assertRaises(ValueError):
                Extractor(env_path=self.env, **opts)

    def test_peak_rates_and_truncated_output(self):
        self.http.side_effect = [reply('{"shared_specs":[')]
        with patch("pipelines.video_intake.extractor._beijing_now", return_value=datetime(2026, 12, 25, 10)):
            result = self.extract()
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["cost_cny"], 0.000842)
        self.assertFalse((self.config.specs_dir(*self.key) / "extracted.json").exists())
