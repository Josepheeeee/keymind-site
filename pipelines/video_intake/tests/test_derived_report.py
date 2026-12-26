"""只用临时目录中的衍生产物检查证据归属、排序和计费口径。"""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from pipelines.video_intake.catalog import PILOT_IDS
from pipelines.video_intake.config import IntakeConfig
from pipelines.video_intake.report import build_derived_reports
from pipelines.video_intake.schemas import Product
from pipelines.video_intake.state import atomic_json


class DerivedReportTests(unittest.TestCase):
    def setUp(self):
        self.config = IntakeConfig(root=Path(self.enterContext(tempfile.TemporaryDirectory())))
        self.root = self.config.derived_dir
        self.rows = []
        self.state = SimpleNamespace(config=self.config, derived_rows=lambda: self.rows)
        self.catalog = {pid: Product(pid, "键盘", "示例品牌", pid)
                        for pid in ("KM0001", "KM0002", "KM0003")}

    def add_video(self, sid, **changes):
        row = dict(platform="bilibili", source_id=sid, product_ids=["KM0001"],
                   audio_status="done", specs_status="done", model_name="deepseek-flash",
                   prompt_tokens=11, completion_tokens=22, cost_cny=0.000077)
        self.rows.append({**row, **changes})
        audio = self.config.clips_dir("bilibili", sid)
        specs = self.config.specs_dir("bilibili", sid)
        audio.mkdir(parents=True)
        specs.mkdir(parents=True)
        return audio, specs

    def read(self, path):
        return json.loads((self.root / path).read_text("utf-8"))

    def test_conflicts_variants_evidence_and_highest_score(self):
        for i, value in enumerate(("4000", "5000")):
            audio, specs = self.add_video(f"BV{i}")
            (audio / "clip_01.wav").touch()
            clip = dict(file="clip_01.wav", score=0.5 + i / 10, rank=1,
                        sample_rate=(44100, 48000)[i], start_sec=10, end_sec=14)
            atomic_json(audio / "clips.json", {"clips": [clip], "switch_hints": ["青轴"]})
            source = dict(quote=f"电池容量{value}毫安时", start_sec=2.1, end_sec=3.5)
            atomic_json(specs / "extracted.json", {
                "shared_specs": [dict(source, field="电池容量", value=value, unit="mAh")],
                "variant_specs": [dict(source, field="轴体", value="青轴", switch_name="青轴",
                                       color_name=color, unit="") for color in ("黑", "白")],
                "classified_segments": [dict(source, category="connectivity_and_battery")],
                "pros": [dict(source, point="续航长")], "cons": [dict(source, point="重量大")],
                "ungrounded_dropped": 2,
            })
        summary = build_derived_reports(self.state, self.catalog)
        self.assertEqual(summary, self.read("index/derived_summary.json"))
        self.assertEqual(summary["total_clips"], 2)
        self.assertEqual(summary["sample_rates"], {"44100": 1, "48000": 1})
        self.assertEqual(summary["models"], ["deepseek-flash"])
        self.assertEqual(summary["ungrounded_dropped"], 4)
        self.assertEqual(summary["cost_cny"], 0.000154)
        self.assertEqual(summary["total_tokens"], 66)
        self.assertEqual(summary["covered_products"], 1)
        product = self.read("products/KM0001.json")
        evidence = product["shared_specs"]["电池容量"]
        self.assertEqual([(e["source_id"], e["value"]) for e in evidence],
                         [("BV0", "4000"), ("BV1", "5000")])
        self.assertEqual(evidence[1]["start_sec"], 2.1)
        self.assertIn("5000", evidence[1]["quote"])
        self.assertEqual({v["color_name"]: len(v["specs"]) for v in product["variant_specs"]},
                         {"黑": 2, "白": 2})
        self.assertEqual(len(product["classified_segments"]), 10)
        self.assertEqual(len(product["classified_segments"]["connectivity_and_battery"]), 2)
        self.assertEqual(product["clips"][0]["path"], "clips/bilibili/BV1/clip_01.wav")
        self.assertEqual(product["clips"][0]["switch_hints"], ["青轴"])
        self.assertFalse(product["clips"][0]["version_verified"])
        self.assertEqual(self.read("products/KM0003.json")["clips"], [])
        md = (self.root / "index/pilot_inspection.md").read_text("utf-8")
        for value in ("KM0003", "../products/KM0001.json", "../clips/bilibili/BV1/clip_01.wav",
                      "48 kHz", "4000", "5000", "青轴", "续航长", "重量大", "0.000154"):
            self.assertIn(value, md)
        self.assertFalse((self.config.root / "raw").exists())

    def test_multi_product_attribution_and_scope(self):
        audio, specs = self.add_video("BV1", product_ids=["KM0001", "KM0002"])
        (audio / "clip_01.wav").touch()
        atomic_json(audio / "clips.json", {
            "clips": [dict(file="clip_01.wav", score=88, sample_rate=44100)],
        })
        self.add_video("BV2", product_ids=["KM0004"])
        atomic_json(specs / "extracted.json", {
            "pros": [{"point": "有小键盘", "product_id": "KM0002"}, {"point": "归属不明"}],
            "ungrounded_dropped": 1,
        })
        summary = build_derived_reports(self.state, self.catalog)
        self.assertEqual(summary["total_assets"], 1)
        self.assertEqual(summary["total_clips"], 1)
        self.assertEqual(summary["videos_with_clips"], 1)
        self.assertEqual(summary["specs_extracted"], 1)
        self.assertEqual(summary["total_tokens"], 33)
        self.assertEqual(summary["ungrounded_dropped"], 1)
        self.assertEqual(self.read("products/KM0001.json")["pros"], [])
        for pid in ("KM0001", "KM0002"):
            self.assertTrue(self.read(f"products/{pid}.json")["clips"][0]["needs_attribution"])
        self.assertEqual([p["point"] for p in self.read("products/KM0002.json")["pros"]], ["有小键盘"])
        self.assertFalse((self.root / "products/KM0004.json").exists())

    def test_initial_single_product_extraction_does_not_spread_after_late_link(self):
        _, specs = self.add_video("BV1", product_ids=["KM0001", "KM0002"], audio_status="no_clip")
        atomic_json(specs / "extracted.json", {
            "product_ids": ["KM0001"], "cons": [{"point": "缺少[说明](url)\n<script>"}],
        })
        first = build_derived_reports(self.state, self.catalog)
        self.assertEqual(first, build_derived_reports(self.state, list(self.catalog.values())))
        self.assertEqual(len(self.read("products/KM0001.json")["cons"]), 1)
        self.assertEqual(self.read("products/KM0002.json")["cons"], [])
        report = (self.root / "index/pilot_inspection.md").read_text("utf-8")
        self.assertNotIn("[说明](url)", report)
        self.assertNotIn("<script>", report)

    def test_skip_pending_failure_and_missing_output(self):
        self.add_video("BV1", audio_status=None, specs_status="skipped_typing")
        _, stale = self.add_video("BV2", audio_status="failed", specs_status="failed")
        atomic_json(stale / "extracted.json", {"pros": [{"point": "过期"}]})
        self.add_video("BV3", audio_status="no_clip", specs_status="skipped_short_subtitle")
        self.add_video("BV4", audio_status="no_clip", specs_status=None)
        self.add_video("BV5", audio_status="no_clip", specs_status="done")
        self.add_video("BV6", audio_status="no_clip", specs_status="deferred")
        summary = build_derived_reports(self.state, self.catalog)
        self.assertEqual(summary["specs_skipped"], 2)
        self.assertEqual(summary["specs_failed"], 1)
        self.assertEqual(summary["specs_pending"], 2)
        self.assertEqual(summary["audio_failed"], 1)
        self.assertEqual(summary["audio_pending"], 1)
        self.assertEqual(summary["no_clip"], 4)
        self.assertEqual(summary["artifact_errors"], ["specs/bilibili/BV5/extracted.json"])
        self.assertEqual(self.read("products/KM0001.json")["pros"], [])

    def test_projection_uses_latest_cost_without_retries_and_includes_empty_products(self):
        _, folder = self.add_video("BV1", audio_status="no_clip", cost_cny=0.02)
        atomic_json(folder / "extracted.json", {"cost_cny": 0.014, "completion_tokens": 9})
        catalog = [Product(pid, "键盘", "示例", pid) for pid in PILOT_IDS]
        result = build_derived_reports(self.state, catalog)
        self.assertEqual(result["cost_cny"], 0.02)
        self.assertEqual(result["latest_extractions"]["cost_cny"], 0.014)
        self.assertEqual(result["projected_976_cny"], 0.976)
        self.assertNotIn("projected_976_cny", build_derived_reports(self.state, self.catalog))
