"""只替换网络、模型和 FFmpeg 边界，使用真实队列、PCM 文件、SQLite 和 CLI。"""
from collections import Counter
from contextlib import redirect_stdout, redirect_stderr
from dataclasses import replace
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from threading import Barrier, Event, Lock, get_ident
import unittest
from unittest.mock import patch
import wave

from pipelines.video_intake.__main__ import main
from pipelines.video_intake.asr import format_srt
from pipelines.video_intake.catalog import load_catalog, video_products
from pipelines.video_intake.config import IntakeConfig, PLATFORMS
from pipelines.video_intake.download import AudioCorruptError
from pipelines.video_intake.providers.base import CookieExpiredError, RiskControlError, SearchParseError
from pipelines.video_intake.report import verify
from pipelines.video_intake.runner import CircuitBreaker, FetchWorker, Runner
from pipelines.video_intake.schemas import (AudioMeta, Candidate, ErrorCode, IssueRecord, OcrCard,
                                            RawMeta, SubtitleMeta, VoiceInfo, sanitize_detail)
from pipelines.video_intake.state import IntakeState


def candidate(sid, label="Rainy75 评测", platform="bilibili", **kwargs):
    return Candidate(platform, sid, f"https://www.{platform}.com/{sid}", label,
                     duration_sec=40, **kwargs)


def decode(path):
    with wave.open(str(path)) as wav:
        frames = wav.getnframes()
        if len(wav.readframes(frames)) != frames * 2:
            raise ValueError("PCM 长度错误")
        return AudioMeta(path.name, "pcm_s16le", wav.getframerate(), wav.getnchannels(),
                         path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest(),
                         True, frames / wav.getframerate())


class Provider:
    def __init__(self, platform, response):
        self.platform = platform
        self.response = response
        self.queries = []

    def search(self, query, page=1, limit=20):
        self.queries.append(query)
        return self.response(query) if callable(self.response) else self.response

    def enrich(self, c):
        return c


class Media:
    def __init__(self):
        self.fetches, self.videos, self.transcripts, self.ocr = [], [], [], []
        self.faults = {}
        self.overlap = False
        self.gpu_started, self.second_fetch = Event(), Event()
        self.threads = {}
        self.lock = Lock()
        self.asr_errors = 0

    def fetch(self, c, directory):
        with self.lock:
            self.threads["fetch"] = get_ident()
            self.fetches.append(c.key)
            second = len(self.fetches) == 2
        if self.overlap and second:
            if not self.gpu_started.wait(3):
                raise TimeoutError("GPU 未并发启动")
            self.second_fetch.set()
        if self.faults.get(c.source_id):
            raise self.faults[c.source_id].pop(0)
        path = directory / "audio.wav"
        with wave.open(str(path), "wb") as out:
            out.setparams((1, 2, 8000, 0, "NONE", ""))
            out.writeframes(b"\x00\x00" * 40 * 8000)
        return decode(path)

    def fetch_video(self, c, directory):
        self.videos.append(c.key)
        path = directory / "ocr.mp4"
        path.write_bytes(b"local-frame-fixture")
        return path

    def transcribe(self, meta, products, directory):
        self.threads["gpu"] = get_ident()
        self.transcripts.append(meta.key)
        if self.overlap and len(self.transcripts) == 1:
            self.gpu_started.set()
            if not self.second_fetch.wait(3):
                raise TimeoutError("Fetch 被阻塞")
        if self.asr_errors:
            self.asr_errors -= 1
            raise RuntimeError("本地 ASR 异常")
        if meta.video_type == "typing":
            return SubtitleMeta("none"), VoiceInfo("test-vad", 40, 0, 0, [], [])
        data = format_srt([(0.1, 2.1, "评测片段")]).encode()
        (directory / "timeline.srt").write_bytes(data)
        return (SubtitleMeta("asr_funasr", "timeline.srt", 1, hashlib.sha256(data).hexdigest()),
                VoiceInfo("test-vad", 40, .05, .1, [[.1, 2.1]], [[4, 8]]))

    def process(self, meta, products, directory):
        self.ocr.append(meta.key)
        if not (directory / "ocr.mp4").is_file():
            raise FileNotFoundError("缺少本地画面")
        return [OcrCard(1.5, "型号", .91)]


class PipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_catalog()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = IntakeConfig(root=Path(tmp.name), cooldown=0, delays={p: (0, 0) for p in PLATFORMS})
        self.state = self.enterContext(IntakeState(self.config))
        self.media = Media()
        self.one = self.catalog[:1]
        self.index = self.config.index_dir

    def runner(self, *providers):
        return Runner(self.state, self.catalog, providers={p.platform: p for p in providers},
                      downloader=self.media, transcriber=self.media, ocr=self.media)

    def cli(self, *args):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return main(["--root", str(self.config.root), *args])

    def read(self, name):
        return json.loads((self.index / name).read_text("utf-8"))

    def test_checkpoints_require_every_selected_platform_and_survive_reopen(self):
        platforms = ("bilibili", "douyin")
        self.state.mark_product_done("KM0001", "bilibili")
        self.state.mark_product_done("KM0001", "xiaohongshu")
        for platform in platforms:
            self.state.mark_product_done("KM0002", platform)
        with self.state.transaction() as db:
            db.execute("UPDATE product_checkpoints SET status='pending' WHERE platform='douyin'")
        self.assertEqual(self.state.checkpoint_done_ids(platforms), set())
        self.state.mark_product_done("KM0002", "douyin")
        with IntakeState(self.config) as reopened:
            self.assertEqual(reopened.checkpoint_done_ids([]), set())
            self.assertEqual(reopened.checkpoint_done_ids(["bilibili"]), {"KM0001", "KM0002"})
            self.assertEqual(reopened.checkpoint_done_ids([*platforms, "douyin"]), {"KM0002"})
            self.assertEqual(reopened.resumable_products(self.catalog[2::-1], platforms),
                             [self.catalog[2], self.catalog[0]])

    def test_pass_checkpoints_validate_and_never_downgrade_done(self):
        platforms = ("bilibili", "douyin")
        self.state.mark_product_done("KM0001", "bilibili")
        for platform in platforms:
            self.state.mark_product_done("KM0001", platform, status="pass1_done")
        self.assertEqual(self.state.checkpoint_done_ids(platforms, max_passes=1), {"KM0001"})
        self.assertEqual(self.state.checkpoint_done_ids(platforms), set())
        self.assertEqual(self.state.checkpoint_done_ids(["bilibili"]), {"KM0001"})
        with self.assertRaises(ValueError):
            self.state.mark_product_done("KM0001", "douyin", status="pending")
        for value in (0, 3, 1.0, True, "1"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.state.checkpoint_done_ids([], max_passes=value)

    def test_resume_skips_clean_first_pass_only_until_two_passes_requested(self):
        self.state.config = replace(self.config, max_passes=1)
        provider = Provider("bilibili", [])
        runner = self.runner(provider)
        runner.run(self.one, "fetch")
        self.assertTrue(provider.queries)
        self.assertNotIn("Rainy75", provider.queries)
        self.assertEqual(self.state.rows("SELECT status FROM product_checkpoints")[0][0], "pass1_done")
        self.state.mark_product_done("KM0002", "bilibili")
        provider.queries.clear()
        with redirect_stdout(io.StringIO()):
            runner.run(self.catalog[:2], "fetch", resume=True)
            self.assertFalse(provider.queries)
            self.state.config = self.config
            self.runner(provider).run(self.catalog[:2], "fetch", resume=True)
        self.assertIn("Rainy75", provider.queries)
        self.assertEqual([(json.loads(row[0]), row[1]) for row in self.state.rows(
            "SELECT product_ids, passes_completed FROM runs ORDER BY id")],
            [(["KM0001"], 1), (["KM0001"], 2)])
        self.assertEqual(self.state.checkpoint_done_ids(["bilibili"]), {"KM0001", "KM0002"})

    def test_single_pass_fills_quota_with_compilation_and_marks_done(self):
        self.state.config = replace(self.config, max_passes=1, review_target=3, typing_target=2)
        shared = candidate("shared", "Rainy75 横评")
        singles = [candidate(f"r{i}", f"Rainy75 评测 {i}") for i in range(2)]
        singles += [candidate(f"t{i}", f"Rainy75 试打 {i}") for i in range(2)]
        result = self.runner(Provider("bilibili", [shared, *singles])).run(self.one)
        self.assertEqual(result["by_pass"], {"1": 5})
        self.assertIn(shared.key, self.media.fetches)
        self.assertEqual(self.state.checkpoint_done_ids(["bilibili"]), {"KM0001"})

    def test_single_pass_risk_retains_resume_eligibility(self):
        self.state.config = replace(self.config, max_passes=1)
        provider = Provider("bilibili", [])
        with patch.object(provider, "search", side_effect=RiskControlError("风控")):
            self.runner(provider).run(self.one, "fetch")
        self.assertEqual(self.state.resumable_products(self.one, ["bilibili"], max_passes=1), self.one)

    def test_resume_skips_fetched_assets_and_clean_zero_hits_but_gpu_still_runs(self):
        def search(query):
            if len(provider.queries) == 1:
                raise RiskControlError("v_voucher")
            return [candidate("partial")]

        provider = Provider("bilibili", search)
        runner = self.runner(provider)
        runner.run(self.catalog[:2], "fetch")
        # 第一款遇过风控，只有下载记录。第二款两遍搜完，零素材也有检查点。
        self.assertEqual(self.state.covered_product_ids(), {"KM0001"})
        self.assertEqual(self.state.checkpoint_done_ids(self.config.platforms), {"KM0002"})
        self.assertEqual(self.state.under_quota(self.catalog[:2]), self.catalog[:2])
        provider.queries.clear()
        with redirect_stdout(io.StringIO()) as output:
            runner.run(iter(self.catalog[:3]), "fetch", resume=True)
        self.assertIn("断点续跑：跳过 2 款已覆盖或已完成商品，待采集 1 款", output.getvalue())
        self.assertEqual(json.loads(self.state.rows("SELECT product_ids FROM runs ORDER BY id DESC")[0][0]),
                         ["KM0003"])
        self.assertTrue(provider.queries)
        self.assertFalse(any("Rainy" in q or "Crush" in q for q in provider.queries))
        runner.run(self.one, "gpu", resume=True)
        self.assertEqual(self.media.transcripts, [("bilibili", "partial")])
        with self.state.transaction() as db:
            db.execute("UPDATE raw_assets SET fetch_status='failed'")
        self.assertEqual(self.state.covered_product_ids(), set())

    def test_resume_retries_risk_circuit_and_expired_products(self):
        self.state.config = replace(self.config, risk_threshold=1)

        def blocked(query):
            raise RiskControlError("v_voucher")

        def expired(query):
            raise CookieExpiredError("登录失效")

        provider = Provider("bilibili", blocked)
        runner = self.runner(provider)
        products = self.catalog[:2]
        runner.run(products, "fetch")
        self.assertEqual({(i.product_id, i.code) for i in self.state.issues()},
                         {("KM0001", ErrorCode.RISK), ("KM0001", ErrorCode.CIRCUIT),
                          ("KM0002", ErrorCode.CIRCUIT)})
        for response in (expired, []):
            self.assertEqual(self.state.resumable_products(products, self.config.platforms), products)
            provider.response = response
            provider.queries.clear()
            with redirect_stdout(io.StringIO()):
                runner.run(products, "fetch", resume=True)
            self.assertTrue(provider.queries)
        self.assertTrue(any(i.code == ErrorCode.COOKIE for i in self.state.issues()))
        self.assertEqual(self.state.checkpoint_done_ids(self.config.platforms), {"KM0001", "KM0002"})

    def test_full_quota_marks_done_even_without_a_second_pass(self):
        self.state.config = replace(self.config, review_target=3, typing_target=2)
        hits = [candidate(f"r{i}", f"Rainy75 评测 {i}") for i in range(3)]
        hits += [candidate(f"t{i}", f"Rainy75 试打 {i}") for i in range(2)]
        self.runner(Provider("bilibili", hits)).run(self.one, "fetch")
        self.assertEqual(self.state.rows("SELECT passes_completed FROM runs")[0][0], 1)
        self.assertEqual(self.state.checkpoint_done_ids(["bilibili"]), {"KM0001"})
        self.state.config = replace(self.state.config, platforms=("bilibili", "douyin"))
        self.runner().run(self.one, "fetch")
        self.assertEqual(self.state.checkpoint_done_ids(self.state.config.platforms), {"KM0001"})

    def test_resume_preserves_full_derived_range_and_empty_resume_adds_no_run(self):
        self.runner(Provider("bilibili", [candidate("prior")])).run(self.one)
        provider = Provider("bilibili", [])
        runner = self.runner(provider)
        selected = self.catalog[:3]
        ids = [p.product_id for p in selected]
        root = self.config.derived_dir / "index"
        paths = [root / "derived_summary.json", root / "pilot_inspection.md"]
        options = dict(resume=True, with_derived=True, derive_only="clips")
        with (patch("pipelines.video_intake.derived.slice_asset") as cut, redirect_stdout(io.StringIO())):
            result = runner.run(selected, batch_size=1, **options)["derived"]
            self.assertEqual(list(result["summary"]["products"]), ids)
            self.assertEqual(result["summary"]["total_assets"], 1)
            before = [path.read_bytes() for path in paths]
            self.assertEqual(list(json.loads(before[0])["products"]), ids)
            for pid in ids:
                self.assertIn(pid, before[1].decode("utf-8"))
            provider.queries.clear()
            for size in (0, 1):
                empty = runner.run(selected, batch_size=size, **options)["derived"]
                self.assertEqual(empty["summary"], result["summary"])
                self.assertEqual([path.read_bytes() for path in paths], before)
            self.assertEqual(self.state.rows("SELECT COUNT(*) FROM runs")[0][0], 3)
            self.assertEqual(provider.queries, [])
            cut.assert_not_called()

    def test_resume_unbatched_derived_report_includes_skipped_products(self):
        self.state.mark_product_done("KM0001", "bilibili")
        with redirect_stdout(io.StringIO()):
            result = self.runner(Provider("bilibili", [])).run(
                self.catalog[:2], resume=True, with_derived=True, derive_only="clips")
        self.assertEqual(list(result["derived"]["summary"]["products"]), ["KM0001", "KM0002"])
        self.assertEqual(json.loads(self.state.rows("SELECT product_ids FROM runs")[0][0]), ["KM0002"])

    def test_runner_validates_resume_conflicts_before_starting(self):
        for options in (dict(retry_issues=True), dict(multi_switch_ocr_only=True, stage="fetch"),
                        dict(stage="derive")):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, "--resume 不可与"):
                self.runner().run(self.one, resume=True, **options)
        self.assertEqual(self.state.rows("SELECT id FROM runs"), [])

    def test_hd_options_validate_before_collection_and_default_off(self):
        runner = self.runner()
        for options in (dict(upgrade_video_quality=True), dict(video_quality="720p"),
                        dict(with_hd_video_clips=True, stage="fetch"),
                        dict(with_hd_video_clips=True, stage="gpu", multi_switch_ocr_only=True)):
            with self.subTest(options=options), self.assertRaises(ValueError):
                runner.run(self.one, **options)
        self.assertFalse(self.state.rows("SELECT id FROM runs"))
        with patch.object(runner, "_cut_hd_video_clips") as cut:
            self.assertNotIn("hd_video", runner.run(self.one, "gpu"))
            cut.assert_not_called()

    def test_hd_clips_run_after_each_derived_batch_for_selected_ids_only(self):
        self.state.mark_product_done("KM0001", "bilibili")
        runner = self.runner(Provider("bilibili", []))
        events = []
        run_batch = runner._run_batch

        def batch(products, *args, **kwargs):
            result = run_batch(products, *args, **kwargs)
            self.assertFalse(runner.derived.is_alive())
            events.append(("完成", {p.product_id for p in products}))
            return result

        def precut(config, **kwargs):
            events.append(("评测" if "state" in kwargs else "打字音", kwargs["product_ids"]))
            return dict(total_targets=3, newly_cut=1, already_cached=2, failed=0)

        with (patch.object(runner, "_run_batch", side_effect=batch),
              patch("pipelines.video_intake.preview_server.precut_video_clips", side_effect=precut) as typing,
              patch("pipelines.video_intake.showcase.precut_showcase_clips", side_effect=precut) as reviews,
              redirect_stdout(io.StringIO()) as logs):
            result = runner.run(self.catalog[:3], resume=True, batch_size=1, with_derived=True,
                                derive_only="clips", with_hd_video_clips=True, video_quality="1080p",
                                upgrade_video_quality=True)
        self.assertEqual(events, [(step, {pid}) for pid in ("KM0002", "KM0003")
                                  for step in ("完成", "打字音", "评测")])
        for call in typing.call_args_list + reviews.call_args_list:
            self.assertEqual(call.kwargs["quality"], "1080p")
            self.assertTrue(call.kwargs["upgrade_quality"])
        self.assertIs(reviews.call_args.kwargs["state"], self.state)
        self.assertEqual(typing.call_args.kwargs["scope"], "all")
        self.assertEqual(logs.getvalue().count("本批高清视频片段（1080p）"), 2)
        for kind in ("typing", "showcase"):
            counts = result["hd_video"][kind]
            self.assertEqual((counts["newly_cut"], counts["already_cached"], counts["failed"]), (2, 4, 0))

    def test_hd_skips_expired_and_empty_resume(self):
        def expired(query):
            raise CookieExpiredError("已过期")

        runner = self.runner(Provider("bilibili", expired))
        with patch.object(runner, "_cut_hd_video_clips") as cut, redirect_stdout(io.StringIO()):
            result = runner.run(self.one, with_hd_video_clips=True)
            self.assertEqual(result["hd_video"]["typing"]["newly_cut"], 0)
            self.state.mark_product_done("KM0001", "bilibili")
            self.assertIn("hd_video", runner.run(self.one, resume=True, with_hd_video_clips=True))
            cut.assert_not_called()

    def test_hd_failures_are_isolated_from_derive_and_each_other(self):
        with (patch("pipelines.video_intake.preview_server.precut_video_clips",
                    side_effect=RuntimeError("Cookie: PRIVATE")) as typing,
              patch("pipelines.video_intake.showcase.precut_showcase_clips",
                    return_value=dict(newly_cut=1, already_cached=0, failed=0)) as showcase,
              redirect_stdout(io.StringIO()) as logs):
            result = self.runner().run(self.one, "derive", derive_only="clips",
                                       with_hd_video_clips=True, video_quality="best")
        self.assertEqual(typing.call_args.kwargs["quality"], "best")
        showcase.assert_called_once()
        self.assertNotIn("PRIVATE", logs.getvalue())
        self.assertEqual(result["derived"]["failures"], 0)
        self.assertEqual(result["hd_video"]["typing"]["failed"], 1)
        self.assertEqual(result["hd_video"]["showcase"]["newly_cut"], 1)
        self.assertFalse(self.state.issues())

    def test_hd_unexpected_batch_error_cannot_invalidate_or_stop_collection(self):
        runner = self.runner(Provider("bilibili", []))
        with (patch.object(runner, "_cut_hd_video_clips", side_effect=RuntimeError("PRIVATE")),
              redirect_stdout(io.StringIO()) as logs):
            result = runner.run(self.catalog[:2], batch_size=1, with_hd_video_clips=True)
        self.assertEqual(result["hd_video"]["failures"], 2)
        self.assertNotIn("PRIVATE", logs.getvalue())
        self.assertEqual(self.state.checkpoint_done_ids(["bilibili"]), {"KM0001", "KM0002"})

    def test_hd_real_batch_outputs_then_preview_only_upgrades_both_caches(self):
        from pipelines.video_intake.preview_server import main as preview

        source = candidate("BVreview", chapters=[dict(start_sec=0, end_sec=20, title="拆解")])
        self.state.config = replace(self.config, max_passes=1)
        runner = self.runner(Provider("bilibili", [source]))
        runner.sleep = lambda seconds: None

        def slice_clip(config, asset):
            folder = config.clips_dir(*source.key)
            folder.mkdir(parents=True)
            manifest = {"clips": [dict(file="clip_01.wav", score=90, sample_rate=48000,
                                       start_sec=22, end_sec=26)]}
            (folder / "clip_01.wav").write_bytes(b"wav")
            (folder / "clips.json").write_text(json.dumps(manifest), "utf-8")
            return manifest

        def run(cmd, **options):
            target = cmd[cmd.index("-o") + 1] if "yt_dlp" in cmd else cmd[-1]
            Path(target).write_bytes(b"video")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with (patch("pipelines.video_intake.derived.slice_asset", side_effect=slice_clip) as cut,
              patch("pipelines.video_intake.preview_server.resolve_ffmpeg", return_value="ffmpeg"),
              patch("pipelines.video_intake.showcase.resolve_ffmpeg", return_value="ffmpeg"),
              patch("subprocess.run", side_effect=run) as tool, redirect_stdout(io.StringIO())):
            result = runner.run(self.one, with_derived=True, derive_only="clips",
                                with_hd_video_clips=True, video_quality="480p")
            self.assertEqual(result["hd_video"]["typing"]["newly_cut"], 1)
            self.assertEqual(result["hd_video"]["showcase"]["newly_cut"], 1)
            self.assertEqual(tool.call_count, 4)
            args = ["--root", str(self.config.root), "--precut", "--quality", "1080p",
                    "--upgrade-quality", "--showcase", "--delay", "0", "--product-ids", "KM0001"]
            self.assertEqual(preview(args), 0)
            self.assertEqual(tool.call_count, 8)
            self.assertEqual(preview(args), 0)
            self.assertEqual(tool.call_count, 8)
            cut.assert_called_once()
        self.assertEqual(self.media.transcripts, [source.key])
        self.assertEqual(len(self.state.rows("SELECT id FROM runs")), 1)

    def test_batch_size_cli_validates_and_partitions_selected_products(self):
        for args in (["--stage", "gpu", "--batch-size", "-1"],
                     ["--stage", "derive", "--batch-size", "1"],
                     ["--stage", "gpu", "--multi-switch-ocr-only", "--batch-size", "1"]):
            with self.subTest(args=args), self.assertRaises(SystemExit) as error:
                self.cli("--pilot", *args)
            self.assertEqual(error.exception.code, 2)
        for extra in ([], ["--batch-size", "0"], ["--batch-size", "2"]):
            self.assertEqual(self.cli("--stage", "gpu", "--range", "1", "5", *extra), 0)
        ids = [p.product_id for p in self.catalog[:5]]
        runs = self.state.rows("SELECT product_ids FROM runs ORDER BY id")
        self.assertEqual([json.loads(r[0]) for r in runs], [ids, ids, ids[:2], ids[2:4], ids[4:]])

    def test_batches_publish_cumulative_reports_and_resume_without_recutting(self):
        self.state.config = replace(self.config, cooldown=123)
        shared = candidate("shared", "Rainy75 与 Crush80 对比")
        hits = [candidate("first"), candidate("second", "Crush80 评测"), shared]
        runner = self.runner(Provider("bilibili", hits))
        delays = []
        runner.sleep = delays.append
        root = self.config.derived_dir
        checkpoints = []

        def slice_clip(config, asset):
            folder = config.clips_dir(asset["platform"], asset["source_id"])
            folder.mkdir(parents=True, exist_ok=True)
            manifest = {"clips": [{"file": "clip.wav", "score": 85, "sample_rate": 48000}]}
            (folder / "clips.json").write_text(json.dumps(manifest), "utf-8")
            return manifest

        def progress(line, *, flush):
            self.assertTrue(flush)
            self.assertIn(f"{len(checkpoints) % 2 + 1}/2", line)
            summary = json.loads((root / "index/derived_summary.json").read_text("utf-8"))
            inspection = (root / "index/pilot_inspection.md").read_text("utf-8")
            for pid in summary["products"]:
                self.assertTrue((root / "products" / f"{pid}.json").is_file())
                self.assertIn(pid, inspection)
            checkpoints.append((self.read("coverage.json")["completed_assets"],
                                list(summary["products"]), summary["total_clips"]))

        with (patch("pipelines.video_intake.derived.slice_asset", side_effect=slice_clip) as cut,
              patch("pipelines.video_intake.runner.print", side_effect=progress)):
            result = runner.run(self.catalog[:2], batch_size=1, with_derived=True,
                                derive_only="clips", force_derived=True)["derived"]
            self.assertEqual(checkpoints, [(2, ["KM0001"], 2), (3, ["KM0001", "KM0002"], 3)])
            self.assertEqual((result["clips_cut"], result["failures"]), (3, 0))
            self.assertEqual(self.media.fetches.count(shared.key), 1)
            self.assertEqual(delays.count(123), 2)  # 仅两次批内补采
            with IntakeState(self.config) as reopened:
                resumed = Runner(reopened, self.catalog).run(
                    self.catalog[:2], "gpu", batch_size=1, with_derived=True, derive_only="clips")
            self.assertEqual(resumed["derived"]["clips_cut"], 0)
            self.assertEqual(resumed["derived"]["summary"], result["summary"])
            self.assertEqual(checkpoints[2:], [checkpoints[1]] * 2)
            self.assertEqual(cut.call_count, 3)

    def test_batched_retry_selects_issues_first_and_empty_retry_preserves_reports(self):
        runner = self.runner()
        runner.run(self.catalog[:3], "gpu", with_derived=True, derive_only="clips")
        summary = self.config.derived_dir / "index/derived_summary.json"
        before = summary.read_bytes()
        self.assertEqual(self.cli("--retry-issues", "--stage", "gpu", "--batch-size", "1",
                                  "--with-derived", "--derive-only", "clips"), 0)
        self.assertEqual(summary.read_bytes(), before)
        for pid in ("KM0001", "KM0003"):
            self.state.record(IssueRecord(pid, "bilibili", "search", ErrorCode.TIMEOUT, 1))
        self.assertEqual(self.cli("--retry-issues", "--stage", "gpu", "--batch-size", "1",
                                  "--with-derived", "--derive-only", "clips"), 0)
        self.assertEqual(list(json.loads(summary.read_bytes())["products"]), ["KM0001", "KM0003"])
        runs = self.state.rows("SELECT product_ids FROM runs ORDER BY id")
        self.assertEqual([json.loads(r[0]) for r in runs[1:]], [["KM0001"], ["KM0003"]])

    def test_batches_share_model_limit_even_after_request_failure(self):
        hits = [candidate("first"), candidate("second", "Crush80 评测")]
        runner = self.runner(Provider("bilibili", hits))
        runner.run(self.catalog[:2])
        for hit in hits:
            path = self.config.asset_dir(*hit.key) / "timeline.srt"
            sub = SubtitleMeta("native_cc", "timeline.srt", 1, hashlib.sha256(path.read_bytes()).hexdigest())
            self.state.update(hit.key, subtitle=sub)
        settings = {"KEYMIND_API_KEY": "mock-only", "KEYMIND_MODEL_URL": "https://example.invalid"}
        with (patch("pipelines.video_intake.extractor._settings", return_value=settings),
              patch("urllib.request.urlopen", side_effect=TimeoutError) as http, redirect_stdout(io.StringIO())):
            result = runner.run(self.catalog[:2], "gpu", batch_size=1, with_derived=True,
                                derive_only="specs", llm_max_calls=1)["derived"]
        self.assertEqual(http.call_count, 1)
        self.assertEqual((result["llm_calls"], result["failures"], result["deferred"]), (1, 1, 1))

    def test_batches_only_cool_down_between_batches_after_last_pass_trip(self):
        self.state.config = replace(self.config, cooldown=123, risk_threshold=1)
        cooldowns = []

        def search(query):
            # 第一批两遍熔断，第二批第一遍熔断后恢复，末批再次熔断。
            if len(provider.queries) <= 3 or "Zen" in query:
                raise RiskControlError("-352")
            return []

        def sleep(seconds):
            if seconds:
                self.assertEqual(seconds, 123)
                row = self.state.rows("SELECT id, passes_completed FROM runs ORDER BY id DESC LIMIT 1")[0]
                cooldowns.append(tuple(row))

        provider = Provider("bilibili", search)
        runner = self.runner(provider)
        runner.sleep = sleep
        with redirect_stdout(io.StringIO()):
            runner.run(self.catalog[:3], "fetch", batch_size=1)
        self.assertEqual(cooldowns, [(1, 0), (1, 2), (2, 0), (3, 0)])
        self.assertTrue(runner.last_pass_circuit_tripped)
        self.assertEqual([r[0] for r in self.state.rows("SELECT passes_completed FROM runs")], [2, 2, 2])

    def test_batches_stop_after_last_platform_cookie_expires(self):
        self.state.config = replace(self.config, platforms=("bilibili", "douyin"), cooldown=123)

        def expired(query):
            raise CookieExpiredError("过期")

        bili = Provider("bilibili", expired)
        douyin = Provider("douyin", lambda q: expired(q) if "Crush" in q else [])
        runner = self.runner(bili, douyin)
        delays = []
        runner.sleep = delays.append
        with redirect_stdout(io.StringIO()):
            runner.run(self.catalog[:3], "fetch", batch_size=1)
        self.assertEqual(runner.expired, {"bilibili", "douyin"})
        self.assertEqual(len(bili.queries), 1)
        self.assertEqual(delays.count(123), 1)
        self.assertEqual([r[0] for r in self.state.rows("SELECT passes_completed FROM runs ORDER BY id")], [2, 1])
        self.assertEqual(self.read("issue_summary.json")["issues_by_code"]["cookie_expired"]["count"], 2)

    def test_bilibili_shared_empty_roundup_query_is_cached_per_run(self):
        provider = Provider("bilibili", [])
        query = "WOBKEY 键盘 横评"
        self.runner(provider).run(self.catalog[:2], "fetch")
        self.assertEqual(provider.queries.count(query), 1)
        self.assertEqual(self.state.cached("bilibili", query), [])
        self.assertEqual({issue.product_id for issue in self.state.issues()
                          if issue.query == query and issue.code == ErrorCode.ZERO},
                         {"KM0001", "KM0002"})

    def test_download_pool_overlaps_serial_paced_search_and_enrich(self):
        self.state.config = replace(self.config, download_workers=2, review_target=3, typing_target=2,
                                    delays={"bilibili": (3, 6)})
        hits = [candidate(f"r{i}", f"Rainy75 评测 {i}") for i in range(3)]
        hits += [candidate("t1", "Rainy75 雪墨轴 试打"), candidate("t2", "Rainy75 公主轴 试打")]
        # 两条音轨尚在下载时，Fetch 必须能开始下一个查询。
        overlap = Barrier(3, timeout=5)
        calls, downloads, delays = [], [], []
        fetch = self.media.fetch

        def search(query):
            calls.append(("search", get_ident()))
            if len(provider.queries) == 1:
                return hits[:2]
            overlap.wait()
            return hits[2:]

        def enrich(hit):
            calls.append(("enrich", get_ident()))
            return hit

        def download(hit, directory):
            downloads.append(get_ident())
            if hit.source_id in ("r0", "r1"):
                overlap.wait()
            return fetch(hit, directory)

        provider = Provider("bilibili", search)
        provider.enrich = enrich
        self.media.fetch = download
        runner = self.runner(provider)
        runner.sleep = lambda delay: delays.append((delay, get_ident()))
        runner.run(self.one)
        self.assertEqual([stage for stage, _ in calls], ["search", "enrich", "enrich", "search",
                                                         "enrich", "enrich", "enrich"])
        owner = calls[0][1]
        self.assertEqual({thread for _, thread in calls}, {owner})
        self.assertEqual(len(set(downloads)), 2)
        self.assertNotIn(owner, downloads)
        self.assertEqual(len(delays), len(calls) - 1)
        self.assertTrue(all(3 <= delay <= 6 and thread == owner for delay, thread in delays))
        self.assertEqual(self.state.issues(), [])
        self.assertCountEqual(self.media.transcripts, [hit.key for hit in hits])

    def test_reserved_titles_switches_and_quota_skip_leftover_details_and_queries(self):
        self.state.config = replace(self.config, typing_target=2, max_per_product=6)
        reviews = [candidate(f"r{i}", f"Rainy75 评测 {i}") for i in range(8)]
        duplicate = candidate("copy", "ＲＡＩＮＹ 75，评测_0！")
        typing = [candidate("t1", "Rainy75 雪墨轴 试打"), candidate("same", "Rainy75 雪墨轴 打字音"),
                  candidate("t2", "Rainy75 公主轴 试打"), candidate("t3", "Rainy75 灰木轴 试打")]
        provider = Provider("bilibili", [reviews[0], duplicate, *reviews[1:],
                                         candidate("full", "WOBKEY 键盘横评"), *typing,
                                         candidate("tail", "WOBKEY 键盘合集")])
        enriched = []
        release = Event()
        fetch = self.media.fetch

        def enrich(hit):
            enriched.append(hit.key)
            if hit.source_id == "t2":
                release.set()
            return hit

        def download(hit, directory):
            if not release.wait(5):
                raise TimeoutError("未在下载完成前选到新轴")
            return fetch(hit, directory)

        provider.enrich, self.media.fetch = enrich, download
        self.runner(provider).run(self.one)
        self.assertEqual(len(provider.queries), 1)
        self.assertEqual(enriched, [c.key for c in reviews[:4] + typing[:3]])
        self.assertCountEqual(self.media.fetches, [c.key for c in reviews[:4] + typing[:3:2]])
        self.assertEqual(self.state.counts("KM0001", complete=True), {"review": 4, "typing": 2})
        self.assertEqual(self.state.issues(), [])

    def _check_backfill(self, short):
        self.state.config = replace(self.config, download_workers=4, typing_target=2)
        reviews = [candidate(f"r{i}", f"Rainy75 评测 {i}") for i in range(5)]
        typing = [candidate("t1", "Rainy75 雪墨轴 试打"), candidate("t2", "Rainy75 公主轴 试打")]
        provider = Provider("bilibili", lambda q: reviews[:4] + typing if len(provider.queries) == 1
                            else [reviews[4]])
        reserved = Barrier(4, timeout=5)
        fetch = self.media.fetch

        def download(hit, directory):
            if hit.source_id in {"r0", "r1", "r2", "r3"}:
                reserved.wait()
            audio = fetch(hit, directory)
            if hit.source_id == "r0":
                if short:
                    return replace(audio, duration_sec=3)
                raise TimeoutError("传输中断")
            return audio

        self.media.fetch = download
        runner = self.runner(provider)
        runner.run(self.one)
        self.assertCountEqual(self.media.fetches, [hit.key for hit in reviews + typing])
        self.assertCountEqual(self.media.transcripts, [hit.key for hit in reviews[1:] + typing])
        self.assertEqual(self.state.counts("KM0001"), {"review": 4, "typing": 2})
        self.assertFalse(self.config.asset_dir(*reviews[0].key).exists())
        self.assertEqual(runner.out_of_range, {reviews[0].key} if short else set())
        self.assertEqual([issue.code for issue in self.state.issues()], [] if short else [ErrorCode.TIMEOUT])
        self.assertEqual(verify(self.state, decode), [])

    def test_timeout_releases_reserved_quota_for_backfill(self):
        self._check_backfill(short=False)

    def test_out_of_range_releases_reserved_quota_for_backfill(self):
        self._check_backfill(short=True)

    def test_parallel_download_risk_stops_search_during_pacing_until_next_pass(self):
        self.state.config = replace(self.config, risk_threshold=2, download_workers=2,
                                    delays={"bilibili": (3, 6)}, cooldown=600)
        hits = [candidate(f"risk{i}", f"Rainy75 评测 {i}") for i in range(2)]
        resume, pacing, tripped = Event(), Event(), Event()
        in_pass_one = []
        fetch, record = self.media.fetch, self.state.record

        def search(query):
            if resume.is_set():
                return [candidate("recovered")]
            in_pass_one.append(query)
            return hits

        def download(hit, directory):
            if hit.source_id == "recovered":
                return fetch(hit, directory)
            if not pacing.wait(5):
                raise TimeoutError("Fetch 未进入下一次限速等待")
            raise RiskControlError("412")

        def watch(issue):
            record(issue)
            if sum(i.code == ErrorCode.RISK for i in self.state.issues()) == 2:
                tripped.set()

        def delay(seconds):
            if seconds == 600:
                resume.set()
            elif not resume.is_set() and len(provider.queries) == 1 and len(delays) == 2:
                pacing.set()
                tripped.wait(5)
            delays.append(seconds)

        delays = []
        provider = Provider("bilibili", search)
        runner = self.runner(provider)
        runner.sleep, self.media.fetch, self.state.record = delay, download, watch
        runner.run(self.one)
        self.assertTrue(tripped.is_set())
        self.assertEqual(len(in_pass_one), 1)
        self.assertEqual(self.read("coverage.json")["by_pass"], {"2": 1})
        self.assertEqual(self.media.fetches, [("bilibili", "recovered")])
        self.assertEqual(sum(i.code == ErrorCode.RISK for i in self.state.issues()), 2)

    def test_download_trip_blocks_queued_jobs_even_after_late_success(self):
        self.state.config = replace(self.config, risk_threshold=1, download_workers=2, cooldown=600)
        hits = [candidate(f"r{i}", f"Rainy75 评测 {i}") for i in range(4)]
        queued, tripped, resume = Event(), Event(), Event()
        started = Barrier(2, timeout=5)
        calls = []
        fetch, record = self.media.fetch, self.state.record
        provider = Provider("bilibili", lambda q: [] if resume.is_set() else hits)

        def enrich(hit):
            if hit.source_id == "r3":  # 第三条已经排队，前两条仍占着下载线程。
                queued.set()
                tripped.wait(5)
            return hit

        def download(hit, directory):
            calls.append(hit.source_id)
            if hit.source_id in ("r0", "r1"):
                started.wait()
            if hit.source_id == "r0" and queued.wait(5):
                raise RiskControlError("-352")
            if hit.source_id == "r1":
                tripped.wait(5)
            return fetch(hit, directory)

        def watch(issue):
            record(issue)
            if issue.code == ErrorCode.RISK:
                tripped.set()

        provider.enrich, self.media.fetch, self.state.record = enrich, download, watch
        runner = self.runner(provider)
        runner.sleep = lambda delay: resume.set() if delay == 600 else None
        runner.run(self.one)
        self.assertTrue(tripped.is_set())
        self.assertCountEqual(calls, ["r0", "r1"])
        self.assertEqual(self.media.transcripts, [hits[1].key])
        self.assertTrue(any(i.code == ErrorCode.CIRCUIT and i.source_id == "r2" for i in self.state.issues()))

    def test_enrich_success_cannot_mask_repeated_cdn_risk_and_cookie_stops_both_passes(self):
        self.state.config = replace(self.config, download_workers=1, platforms=("bilibili", "douyin"),
                                    cooldown=600)
        reviews = [candidate(f"r{i}", f"Rainy75 评测 {i}") for i in range(5)]
        dy = candidate("dy", "Rainy75 试打", "douyin")
        recorded = [Event() for hit in reviews]
        record = self.state.record
        resume = Event()
        bili = Provider("bilibili", lambda q: [] if resume.is_set() else reviews)
        douyin = Provider("douyin", [dy])
        attempts = []

        def watch(issue):
            record(issue)
            if issue.code == ErrorCode.RISK:
                recorded[int(issue.source_id[1:])].set()

        def enrich(hit):
            index = int(hit.source_id[1:])
            if index:
                recorded[index - 1].wait(5)
            return hit

        def download(hit, directory):
            attempts.append(hit.key)
            if hit.platform == "douyin":
                raise CookieExpiredError("过期")
            raise RiskControlError("412")

        bili.enrich, self.media.fetch, self.state.record = enrich, download, watch
        runner = self.runner(bili, douyin)
        runner.sleep = lambda delay: resume.set() if delay == 600 else None
        runner.run(self.one)
        self.assertCountEqual(attempts, [hit.key for hit in reviews[:3]] + [dy.key])
        self.assertEqual(runner.expired, {"douyin"})
        self.assertTrue(resume.is_set())
        self.assertFalse(self.state.assets())

    def test_fetch_only_shared_typing_compilation_requests_video_once_after_both_links(self):
        first = candidate("solo", "Crush80 雪墨轴 试打")
        shared = candidate("shared", "Rainy75 与 Crush80 雪墨轴 打字音合集")
        provider = Provider("bilibili", [first, shared])
        videos, owners = [], set()
        fetch_video = self.media.fetch_video

        def video(hit, directory):
            meta = RawMeta.from_json(self.state.asset(hit.key)["meta_json"])
            videos.append((get_ident(), meta.product_ids))
            return fetch_video(hit, directory)

        def enrich(hit):
            owners.add(get_ident())
            return hit

        provider.enrich, self.media.fetch_video = enrich, video
        self.runner(provider).run(self.catalog[:2], "fetch")
        self.assertCountEqual(self.media.fetches, [first.key, shared.key])
        self.assertEqual(self.media.videos, [shared.key])
        self.assertIn(videos[0][0], owners)
        self.assertEqual(videos[0][1], ["KM0001", "KM0002"])
        self.runner().run(self.catalog[:2], "gpu")
        self.assertEqual(self.media.ocr, [shared.key])
        self.assertEqual(verify(self.state, decode), [])

    def test_pass_two_failed_single_leaves_room_for_compilation_before_drain(self):
        self.state.config = replace(self.config, download_workers=4)
        shared = candidate("backup", "Rainy75 横评")
        singles = [candidate(f"r{i}", f"Rainy75 评测 {i}") for i in range(4)]
        provider = Provider("bilibili", lambda q: singles if q == "Rainy75" else [shared])
        reserved = Barrier(4, timeout=5)
        fetch = self.media.fetch

        def download(hit, directory):
            if not hit.is_compilation:
                reserved.wait()
            if hit.source_id == "r3":
                raise RuntimeError("下载失败")
            return fetch(hit, directory)

        self.media.fetch = download
        result = self.runner(provider).run(self.one)
        self.assertEqual(result["by_pass"], {"2": 4})
        self.assertEqual(self.state.counts("KM0001", complete=True), {"review": 4})
        self.assertEqual(self.media.ocr, [shared.key])
        self.assertEqual([i.code for i in self.state.issues()], [ErrorCode.DOWNLOAD])
        self.assertEqual(verify(self.state, decode), [])

    def test_real_dual_queue_overlap_bucket_caps_and_repeat(self):
        self.media.overlap = True
        reviews = [candidate(f"r{i}", f"Rainy75 评测 {i}") for i in range(6)]
        typing = [candidate(f"t{i}", f"Rainy 75 打字音 {i}") for i in range(7)]
        provider = Provider("bilibili", [candidate("comp", "Rainy 75 合集"), *reviews, *typing])
        runner = self.runner(provider)
        coverage = runner.run(self.one)
        self.assertTrue(self.media.second_fetch.is_set())
        self.assertNotEqual(self.media.threads["fetch"], self.media.threads["gpu"])
        self.assertEqual(self.state.counts("KM0001", complete=True), {"review": 4, "typing": 5})
        self.assertEqual(self.state.under_quota(self.one), [])
        self.assertCountEqual(self.media.fetches, [c.key for c in reviews[:4] + typing[:5]])
        self.assertEqual(self.state.issues(), [])
        self.assertEqual(coverage["by_pass"], {"1": 9})
        self.assertEqual(coverage["pilot"]["covered_products"], 1)
        self.assertEqual(self.read("coverage.json"), runner.run(self.one))
        self.assertEqual(len(self.media.fetches), len(self.media.transcripts))
        self.assertEqual(len(self.media.fetches), 9)
        self.assertEqual(verify(self.state, decode), [])

    def test_derived_worker_overlaps_fetch_and_gpu_and_is_idempotent(self):
        first, second = candidate("a"), candidate("b", "Rainy75 深度评测")
        provider = Provider("bilibili", [first, second])
        started, second_asr = Event(), Event()
        fetch, transcribe = self.media.fetch, self.media.transcribe
        observations = []

        def wait_for_derived(hit, directory):
            if hit.key == second.key:
                observations.append(started.wait(5))
            return fetch(hit, directory)

        def finish_asr(meta, products, directory):
            result = transcribe(meta, products, directory)
            if meta.key == second.key:
                second_asr.set()
            return result

        def slice_clip(config, asset):
            self.media.threads["derived"] = get_ident()
            if asset["source_id"] == "a":
                started.set()
                observations.append(second_asr.wait(5))
            folder = config.clips_dir(asset["platform"], asset["source_id"])
            folder.mkdir(parents=True)
            manifest = {"clips": [{"file": "clip_01.wav", "score": 85, "sample_rate": 48000}]}
            (folder / "clips.json").write_text(json.dumps(manifest), "utf-8")
            return manifest

        def extract(config, asset, catalog):
            instance.calls += 1
            folder = config.specs_dir(asset["platform"], asset["source_id"])
            folder.mkdir(parents=True)
            (folder / "extracted.json").write_text("{}", "utf-8")
            return dict(status="done", model_name="example", prompt_tokens=10,
                        completion_tokens=20, cost_cny=0.0001)

        self.media.fetch, self.media.transcribe = wait_for_derived, finish_asr
        runner = self.runner(provider)
        with (patch("pipelines.video_intake.derived.slice_asset", side_effect=slice_clip) as cut,
              patch("pipelines.video_intake.derived.Extractor") as model):
            instance = model.return_value
            instance.calls = 0
            instance.extract.side_effect = extract
            first_run = runner.run(self.one, with_derived=True)["derived"]
            self.assertEqual(observations, [True, True])
            self.assertEqual(len(set(self.media.threads.values())), 3)
            self.assertEqual((first_run["clips_cut"], first_run["llm_calls"], first_run["failures"]),
                             (2, 2, 0))
            self.assertEqual(self.state.derived_totals(),
                             dict(prompt_tokens=20, completion_tokens=40, cost_cny=0.0002))
            before = [tuple(row) for row in self.state.rows("SELECT * FROM runs")]
            instance.calls = 0
            with patch("pipelines.video_intake.runner._providers", side_effect=AssertionError("联网")):
                repeat = runner.run(self.one, stage="derive")["derived"]
                self.assertEqual((repeat["clips_cut"], repeat["llm_calls"], repeat["failures"]), (0, 0, 0))
                self.assertEqual(cut.call_count, 2)
                self.assertEqual(instance.extract.call_count, 2)
                self.assertEqual([tuple(row) for row in self.state.rows("SELECT * FROM runs")], before)
        self.assertEqual(verify(self.state, decode), [])

    def test_first_cut_sees_current_ocr_and_specs_in_both_derive_modes(self):
        hit = candidate("mixed", "Rainy75 海棠轴 冰羽轴 试听")
        runner = self.runner(Provider("bilibili", [hit]))
        observed = []
        raw = self.config.asset_dir(*hit.key)
        specs = self.config.specs_dir(*hit.key) / "extracted.json"

        def extract(config, asset, catalog):
            specs.parent.mkdir(parents=True, exist_ok=True)
            specs.write_text("{}", "utf-8")
            return {"status": "done"}

        def cut(config, asset):
            observed.append(((raw / "ocr_cards.json").is_file(), specs.is_file()))
            return {"clips": []}

        with (patch("pipelines.video_intake.derived.Extractor") as model,
              patch("pipelines.video_intake.derived.slice_asset", side_effect=cut)):
            model.return_value.calls = 0
            model.return_value.extract.side_effect = extract
            runner.run(self.one, with_derived=True)
            self.assertEqual(observed, [(True, True)])
            specs.unlink()
            runner.run(self.one, "derive", force_derived=True)
            self.assertEqual(observed, [(True, True)] * 2)

    def test_sidecar_errors_do_not_abort_collection_or_expose_exceptions(self):
        hits = [candidate(str(i), f"Rainy75 评测 {i}") for i in range(3)]
        runner = self.runner(Provider("bilibili", hits))
        with (patch("pipelines.video_intake.derived.slice_asset", side_effect=ValueError("private-detail")),
              patch("pipelines.video_intake.derived.Extractor") as model):
            model.return_value.calls = 0
            model.return_value.extract.side_effect = RuntimeError("private-detail")
            outcome = runner.run(self.one, with_derived=True)
        self.assertEqual(outcome["completed_assets"], 3)
        self.assertEqual(outcome["derived"]["failures"], 6)
        self.assertEqual(len(self.state.pending_derived(["KM0001"])), 3)
        self.assertEqual(self.state.issues(), [])
        for table in ("derived_audio", "derived_specs"):
            self.assertTrue(all(row["status"] == "failed" and "private-detail" not in row["error_detail"]
                                for row in self.state.rows(f"SELECT * FROM {table}")))
        self.assertEqual(verify(self.state, decode), [])

    def test_gpu_notifies_sidecar_and_clips_only_does_not_load_model(self):
        item = candidate("silent", "Rainy75 打字音")
        runner = self.runner(Provider("bilibili", [item]))
        runner.run(self.one, "fetch")
        self.assertFalse(self.state.pending_derived())
        with (patch("pipelines.video_intake.derived.Extractor") as model,
              patch("pipelines.video_intake.derived.slice_asset", return_value={"clips": []}) as cut):
            runner.run(self.one, "gpu", with_derived=True, derive_only="clips")
            self.assertEqual(self.state.derived_rows()[0]["audio_status"], "no_clip")
            self.assertFalse(self.state.pending_derived(only="clips"))
            self.assertEqual(len(self.state.pending_derived(only="specs")), 1)
            self.assertEqual(self.cli("--ids", "KM0001", "--stage", "derive", "--derive-only",
                                      "clips", "--force-derived"), 0)
            self.assertEqual(cut.call_count, 2)
            model.assert_not_called()
        with (patch("pipelines.video_intake.runner._providers", side_effect=AssertionError("联网")),
              patch("urllib.request.urlopen", side_effect=AssertionError("调用模型")) as http):
            self.assertEqual(self.cli("--stage", "derive", "--derive-only", "specs",
                                      "--llm-max-calls", "0", "--llm-budget-cny", "0"), 0)
            self.assertEqual(self.state.derived_rows()[0]["specs_status"], "skipped_typing")
            http.assert_not_called()
        self.assertFalse(self.state.pending_derived())

    def test_derived_foreign_keys_and_shared_asset_cumulative_usage(self):
        hit = candidate("shared", "Rainy75 与 Crush80 对比")
        self.runner(Provider("bilibili", [hit])).run(self.catalog[:2])
        for record in (self.state.record_audio, self.state.record_specs):
            with self.assertRaises(sqlite3.IntegrityError):
                record(("bilibili", "unknown"), "failed")
        self.state.record_audio(hit.key, "no_clip")
        self.state.record_specs(hit.key, "failed", "example", 5, 1, 0.001, "invalid_output")
        self.assertEqual(len(self.state.pending_derived(["KM0002"])), 1)
        self.state.record_specs(hit.key, "done", "example", 15, 2, 0.003)
        self.assertEqual(self.state.derived_totals(["KM0001", "KM0002"]),
                         dict(prompt_tokens=20, completion_tokens=3, cost_cny=0.004))
        self.assertFalse(self.state.pending_derived())
        self.assertEqual(len(self.state.pending_derived(force=True)), 1)
        self.assertFalse(self.state.pending_derived(["KM0003"], force=True))

    def test_invalid_derive_flags_do_not_start_collection(self):
        for args in (["--stage", "fetch", "--with-derived"], ["--force-derived"],
                     ["--multi-switch-ocr-only"], ["--stage", "derive", "--multi-switch-ocr-only"],
                     ["--stage", "gpu", "--multi-switch-ocr-only", "--with-derived"],
                     ["--stage", "derive", "--llm-budget-cny", "nan"],
                     ["--stage", "derive", "--llm-max-calls", "-1"]):
            with self.subTest(args=args), self.assertRaises(SystemExit):
                self.cli("--pilot", *args)

    def test_parallel_offline_specs_resumes_only_deferred_and_failed_requests(self):
        # 9 条超过独立模式的在途队列上限，使用真实 SRT、HTTP 请求构造和落库过程。
        reviews = [candidate(f"r{i}", f"Rainy75 评测 {i}") for i in range(4)]
        typing = [candidate(f"t{i}", f"Rainy75 打字音 {i}") for i in range(5)]
        runner = self.runner(Provider("bilibili", reviews + typing))
        runner.run(self.one)
        for hit in reviews:
            path = self.config.asset_dir(*hit.key) / "timeline.srt"
            sub = SubtitleMeta("native_cc", "timeline.srt", 1, hashlib.sha256(path.read_bytes()).hexdigest())
            self.state.update(hit.key, subtitle=sub)
        raw = {p: p.read_bytes() for p in (self.config.root / "raw").rglob("*") if p.is_file()}
        body = {"usage": {"prompt_tokens": 13, "completion_tokens": 8},
                "choices": [{"message": {"content": json.dumps(dict(
                    classified_segments=[], shared_specs=[], variant_specs=[], pros=[], cons=[]))}}]}
        payload = json.dumps(body).encode()
        settings = {"KEYMIND_API_KEY": "mock-only", "KEYMIND_MODEL_URL": "https://example.invalid"}
        with (patch("pipelines.video_intake.extractor._settings", return_value=settings),
              patch("pipelines.video_intake.derived.slice_asset", return_value={"clips": []}) as cut,
              patch("urllib.request.urlopen", side_effect=TimeoutError) as http,
              patch("pipelines.video_intake.runner._providers") as providers):
            limited = runner.run(self.one, "derive", llm_max_calls=1)["derived"]
            self.assertEqual((limited["llm_calls"], limited["failures"], limited["deferred"]), (1, 1, 3))
            self.assertEqual(cut.call_count, 9)
            self.assertEqual(limited["summary"]["specs_skipped"], 5)
            http.side_effect = lambda *args, **kwargs: io.BytesIO(payload)
            resumed = runner.run(self.one, "derive")["derived"]
            self.assertEqual(resumed["llm_calls"], 4)
            self.assertEqual(resumed["summary"]["total_tokens"], 84)
            repeat = runner.run(self.one, "derive")["derived"]
            self.assertEqual(repeat["llm_calls"], 0)
            self.assertEqual(repeat["summary"], resumed["summary"])
            self.assertEqual(http.call_count, 5)
            self.assertEqual(cut.call_count, 9)
            refreshed = runner.run(self.one, "derive", derive_only="specs", force_derived=True)["derived"]
            self.assertEqual(refreshed["llm_calls"], 4)
            self.assertEqual(refreshed["summary"]["total_tokens"], 168)
            self.assertEqual(refreshed["summary"]["latest_extractions"]["prompt_tokens"], 52)
            capped = runner.run(self.one, "derive", derive_only="specs",
                                force_derived=True, llm_budget_cny=0)["derived"]
            self.assertEqual((capped["llm_calls"], capped["deferred"]), (0, 4))
            self.assertEqual(capped["summary"], refreshed["summary"])
            self.assertEqual(cut.call_count, 9)
            providers.assert_not_called()
        self.assertEqual(raw, {p: p.read_bytes() for p in raw})

    def test_worker_start_or_report_failure_leaves_stage_one_usable(self):
        runner = self.runner(Provider("bilibili", [candidate("first")]))
        with patch("pipelines.video_intake.derived.DerivedWorker.start", side_effect=RuntimeError):
            result = runner.run(self.one, with_derived=True)
        self.assertEqual(result["completed_assets"], 1)
        self.assertEqual(result["derived"]["failures"], 1)
        with (patch("pipelines.video_intake.derived.build_derived_reports", side_effect=OSError),
              patch("pipelines.video_intake.derived.slice_asset", return_value={"clips": []})):
            result = runner.run(self.one, "gpu", with_derived=True, derive_only="clips")
        self.assertEqual(result["derived"]["failures"], 1)
        self.assertEqual(verify(self.state, decode), [])

    def test_pass_two_singles_displace_early_compilations(self):
        def response(q):
            if q == "Rainy75":
                return [candidate(f"new{i}", f"Rainy75 评测 {i}") for i in range(4)]
            return [candidate("comp", "Rainy75 横评")]
        self.runner(Provider("bilibili", response)).run(self.one)
        self.assertCountEqual(self.media.fetches, [("bilibili", f"new{i}") for i in range(4)])
        self.assertEqual(self.state.deficits("KM0001"), {"review": 0, "typing": 5})
        self.assertEqual(self.read("coverage.json")["by_pass"], {"2": 4})

    def test_compilation_shared_with_ocr_feedback_and_persistence(self):
        comp = candidate("shared", "Rainy75 与 Crush80 对比", tags=["键盘"], description="两款",
                         pinned_comment="章节见画面")
        runner = self.runner(Provider("bilibili", [comp]))
        runner.run(self.catalog[:2])
        directory = self.config.asset_dir(*comp.key)
        self.assertEqual([self.media.fetches, self.media.videos, self.media.ocr], [[comp.key]] * 3)
        self.assertFalse((directory / "ocr.mp4").exists())
        self.assertEqual(self.state.rows("PRAGMA journal_mode")[0][0], "wal")
        self.assertEqual(self.state.rows("PRAGMA foreign_keys")[0][0], 1)
        with self.assertRaises(sqlite3.IntegrityError), self.state.transaction() as db:
            db.execute("INSERT INTO asset_products VALUES('douyin','absent','KM0029')")
        with IntakeState(self.config) as reopened:
            self.assertEqual(len(reopened.assets()), 1)
            self.assertTrue(reopened.fetched(comp.key) and reopened.transcribed(comp.key)
                            and reopened.verified(comp.key))
            meta = RawMeta.from_json(reopened.asset(comp.key)["meta_json"])
            self.assertEqual(meta.product_ids, ["KM0001", "KM0002"])
            self.assertEqual(meta.pinned_comment, "章节见画面")
            self.assertEqual(meta.ocr_file, "ocr_cards.json")
            self.assertEqual(verify(reopened, decode), [])
        index = self.read("products_raw.json")
        self.assertEqual(index["KM0001"], index["KM0002"])
        runner.run(self.catalog[:2])
        self.assertEqual(self.media.fetches, [comp.key])
        self.assertEqual(self.media.transcripts, [comp.key])
        self.assertFalse(list(self.config.root.rglob("*.tmp")))

    def test_multi_switch_ocr_only_reconciles_skips_without_search_audio_or_asr(self):
        pair = candidate("multi", "Rainy75 海棠轴 冰羽轴 评测")
        typing = candidate("typing", "Rainy75 海棠轴 冰羽轴 纯试打")
        covered = candidate("covered", "Rainy75 海棠轴 冰羽轴 试打", chapters=[
            {"title": "海棠轴", "start_sec": 0, "end_sec": 20},
            {"title": "冰羽轴", "start_sec": 20, "end_sec": 40}])
        single = candidate("single", "Rainy75 冰羽轴 试打")
        hits = [pair, typing, covered, single]
        provider = Provider("bilibili", hits)
        runner = self.runner(provider)
        with patch("pipelines.video_intake.runner.needs_ocr", return_value=False):
            runner.run(self.one)
        self.assertEqual(len(self.state.assets()), 4)
        original = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.config.root.rglob("*")
                    if p.name in {"audio.wav", "timeline.srt", "voice.json"}}
        provider.queries.clear()
        self.media.transcripts.clear()
        self.media.fetches.clear()
        args = ["--pilot", "--multi-switch-ocr-only", "--stage"]
        with (patch("pipelines.video_intake.__main__.Runner", return_value=runner),
              patch("pipelines.video_intake.derived.Extractor") as api):
            for _ in range(2):
                self.assertEqual(self.cli(*args, "fetch"), 0)
                self.assertEqual(self.cli(*args, "fetch"), 0)
                self.assertEqual(self.cli(*args, "gpu"), 0)
            api.assert_not_called()
        self.assertFalse(provider.queries or self.media.transcripts or self.media.fetches)
        for calls in (self.media.videos, self.media.ocr):
            self.assertCountEqual(calls, [pair.key, typing.key])
        for hit in hits:
            self.assertEqual(self.state.asset(hit.key)["ocr_status"], "done" if hit in hits[:2] else "skipped")
        self.assertFalse(list(self.config.root.rglob("ocr.mp4")))
        self.assertEqual(original, {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in original})
        self.assertEqual(verify(self.state, decode), [])

    def test_chapter_first_fetch_then_offline_gpu_and_cli(self):
        hits = [candidate("chapters", "Rainy75 横评", chapters=[
                    {"title": "Rainy 75", "start_sec": 2, "end_sec": 15}]),
                candidate("unclear", "Rainy75 合集"), candidate("typing", "Rainy75 sound test")]
        provider = Provider("bilibili", hits)
        with patch("pipelines.video_intake.__main__.Runner", return_value=self.runner(provider)):
            self.assertEqual(self.cli("--stage", "fetch", "--range", "1", "KM0001"), 0)
        self.assertEqual(self.media.transcripts, [])
        self.assertEqual(self.media.videos, [hits[1].key])
        self.assertEqual(self.read("coverage.json")["completed_assets"], 0)
        self.assertTrue(verify(self.state, decode))
        with (patch("pipelines.video_intake.runner._providers", side_effect=AssertionError("联网")),
              patch("pipelines.video_intake.runner.Downloader.fetch", side_effect=AssertionError("联网")),
              patch("pipelines.video_intake.runner.Downloader.fetch_video", side_effect=AssertionError("联网")),
              patch("pipelines.video_intake.runner.Transcriber", return_value=self.media),
              patch("pipelines.video_intake.runner.OcrEngine", return_value=self.media),
              patch("pipelines.video_intake.download.verify_audio", side_effect=decode)):
            self.assertEqual(self.cli("--stage", "gpu"), 0)
            self.assertEqual(self.cli("--stage", "gpu", "--ids", "KM0001"), 0)
            self.assertEqual(self.cli("--verify"), 0)
            before = {p: p.read_bytes() for p in self.index.glob("*.json*")}
            self.assertEqual(self.cli("--report"), 0)
            self.assertEqual({p: p.read_bytes() for p in before}, before)
        self.assertEqual(len(self.media.transcripts), 3)
        self.assertEqual(self.media.ocr, [hits[1].key])

    def test_circuit_trip_other_platform_progress_cooldown_and_recovery(self):
        self.state.config = replace(self.config, platforms=PLATFORMS)
        cb = CircuitBreaker()
        cb.risk()
        cb.risk()
        cb.success()
        cb.risk()
        self.assertFalse(cb.is_open)
        def risk(query):
            if len(bili.queries) <= 3:
                raise RiskControlError("captcha")
            return [candidate("pass2")]
        bili = Provider("bilibili", risk)
        douyin = Provider("douyin", [candidate("dy", "Rainy75 试打", "douyin")])
        runner = self.runner(douyin, bili)
        cooldown = []
        runner.sleep = lambda seconds: cooldown.append(len(bili.queries))
        runner.run(self.one)
        codes = Counter(i.code for i in self.state.issues())
        self.assertEqual(codes[ErrorCode.RISK], 3)
        self.assertEqual(codes[ErrorCode.CIRCUIT], 1)
        self.assertIn(3, cooldown)
        self.assertEqual(self.media.fetches, [("douyin", "dy"), ("bilibili", "pass2")])
        self.assertEqual(self.read("coverage.json")["by_pass"], {"1": 1, "2": 1})
        summary = self.read("issue_summary.json")
        self.assertEqual(summary["passes_completed"], 2)
        self.assertEqual(summary["issues_by_code"]["captcha_or_risk_control"]["count"], 3)

    def test_per_item_retryable_and_nonretryable_failures(self):
        self.media.faults = {"broken": [AudioCorruptError("损坏")], "timeout": [TimeoutError()],
                             "again": [RuntimeError("失败"), RuntimeError("失败")]}
        self.media.asr_errors = 1
        hits = [candidate(x, f"Rainy75 评测 {x}") for x in ("broken", "again", "timeout", "ok")]
        runner = self.runner(Provider("bilibili", hits))
        runner.run(self.one)
        codes = Counter(i.code for i in self.state.issues())
        self.assertEqual(codes, {ErrorCode.AUDIO: 1, ErrorCode.DOWNLOAD: 2, ErrorCode.ASR: 1,
                                 ErrorCode.TIMEOUT: 1})
        self.assertNotIn(ErrorCode.AUDIO, [x.code for x in self.state.issues(retryable=True)])
        self.assertEqual(Counter(k[1] for k in self.media.fetches),
                         {"ok": 1, "timeout": 2, "broken": 1, "again": 2})
        self.assertEqual(self.media.transcripts.count(("bilibili", "ok")), 2)
        self.assertEqual(verify(self.state, decode), [])
        with patch("pipelines.video_intake.__main__.Runner", return_value=runner):
            self.assertEqual(self.cli("--retry-issues"), 0)
        self.assertIn(("bilibili", "again"), self.media.transcripts)
        self.assertEqual(self.media.fetches.count(("bilibili", "broken")), 1)
        self.assertEqual(self.media.fetches.count(("bilibili", "ok")), 1)

    def test_corrupt_meta_does_not_block_remaining_offline_jobs(self):
        first, second = candidate("a"), candidate("b", "Rainy75 开箱")
        runner = self.runner(Provider("bilibili", [first, second]))
        runner.run(self.one, "fetch")
        with self.state.transaction() as db:
            db.execute("UPDATE raw_assets SET meta_json='{' WHERE source_id='a'")
        runner.run(self.one, "gpu")
        self.assertEqual(self.state.asset(first.key)["asr_status"], "failed")
        self.assertTrue(self.state.transcribed(second.key))
        self.assertEqual(self.state.issues()[0].code, ErrorCode.ASR)
        self.assertTrue(verify(self.state, decode))

    def test_brand_roundup_enrich_and_new_link_rechecks_ocr(self):
        comp = candidate("late", "WOBKEY 三款键盘横评")
        provider = Provider("bilibili", [comp])
        provider.enrich = lambda c: replace(c, description="Crush 80", chapters=[
            {"title": "Rainy75", "start_sec": 1, "end_sec": 10}])
        runner = self.runner(provider)
        runner.run(self.one)
        self.assertEqual(self.state.asset(comp.key)["ocr_status"], "skipped")
        runner.run(self.catalog[1:2])
        self.assertEqual(self.media.fetches, [comp.key])
        self.assertEqual(self.media.transcripts, [comp.key])
        self.assertEqual(self.media.videos, [comp.key])
        self.assertEqual(self.state.asset(comp.key)["ocr_status"], "done")
        self.assertFalse(verify(self.state, decode))

    def test_lost_ocr_video_offline_detects_then_fetch_replenishes(self):
        comp = candidate("missing", "Rainy75 横评")
        runner = self.runner(Provider("bilibili", [comp]))
        runner.run(self.one, "fetch")
        (self.config.asset_dir(*comp.key) / "ocr.mp4").unlink()
        runner.run(self.one, "gpu")
        self.assertEqual(self.media.videos, [comp.key])
        self.assertEqual(self.state.asset(comp.key)["ocr_status"], "needs_video")
        self.assertTrue(verify(self.state, decode))
        runner.run(self.one, "fetch")
        runner.run(self.one, "gpu")
        self.assertEqual(self.media.videos, [comp.key, comp.key])
        self.assertEqual(self.media.fetches, [comp.key])
        self.assertEqual(self.media.transcripts, [comp.key])
        self.assertFalse(verify(self.state, decode))

    def test_reconfigured_total_limit_with_existing_sources(self):
        reviews = [candidate(f"review{i}", f"Rainy75 评测 {i}") for i in range(5)]
        self.state.config = replace(self.config, review_target=5)
        self.runner(Provider("bilibili", reviews)).run(self.one)
        self.state.config = replace(self.config, review_target=3, typing_target=3, max_per_product=6)
        typing = [candidate(f"typing{i}", f"Rainy75 试打 {i}") for i in range(3)]
        self.runner(Provider("bilibili", typing)).run(self.one)
        self.assertEqual(self.state.counts("KM0001"), {"review": 5, "typing": 1})

    def test_retry_ocr_timeout_never_repeats_transcription_or_audio(self):
        hit = candidate("unclear", "声音实测", tags=["Rainy75"])
        runner = self.runner(Provider("bilibili", [hit]))
        fetch = self.media.fetch_video
        def fail_once(c, directory):
            self.media.fetch_video = fetch
            raise TimeoutError("补画面超时")
        self.media.fetch_video = fail_once
        runner.run(self.one)
        self.assertEqual([x.code for x in self.state.issues()], [ErrorCode.TIMEOUT])
        self.assertEqual(self.state.asset(hit.key)["ocr_status"], "done")
        self.assertEqual(self.media.fetches, [hit.key])
        self.assertEqual(self.media.transcripts, [hit.key])
        self.assertFalse(verify(self.state, decode))

    def test_cookie_parse_zero_hit_and_secret_sanitization(self):
        self.state.config = replace(self.config, platforms=PLATFORMS)
        def expired(q):
            raise CookieExpiredError("Cookie: SESSDATA=secret1; sessionid=secret2")
        def invalid(q):
            raise SearchParseError("Authorization: Bearer secret3")
        bili = Provider("bilibili", expired)
        self.runner(bili, Provider("douyin", invalid), Provider("xiaohongshu", [])).run(self.one)
        self.assertEqual(len(bili.queries), 1)
        self.assertEqual({x.code for x in self.state.issues()}, {ErrorCode.COOKIE, ErrorCode.PARSE, ErrorCode.ZERO})
        self.assertEqual({x.code for x in self.state.issues(retryable=True)}, {ErrorCode.ZERO})
        self.assertNotIn("secret", (self.index / "issues.jsonl").read_text("utf-8"))
        for message in ('{"access_token": "secret"}', "Authorization: Basic secret",
                        "https://name:secret@example.org/v?xsec_token=secret&foo=secret",
                        "sessionid=secret", "api_key=secret", "SESSDATA=secret", "Cookie: a=secret;b=secret"):
            self.assertNotIn("secret", sanitize_detail(message))
        with self.assertRaises(ValueError):
            IssueRecord("KM0001", "douyin", "search", "unknown", 1)

    def test_enriched_typing_tag_rechecks_bucket_and_target(self):
        self.state.config = replace(self.config, typing_target=2)
        hits = [candidate(f"switch{i}", f"Hi75 + 冰魄轴，听听声音 {i}") for i in range(3)]
        provider = Provider("bilibili", hits)
        provider.enrich = lambda item: replace(item, tags=["打字音"])
        self.runner(provider).run([self.catalog[903]])
        self.assertEqual(self.state.counts("KM0904"), {"typing": 2})
        self.assertEqual(len(self.media.fetches), 2)
        self.assertFalse(verify(self.state, decode))

    def test_xhs_card_without_duration_is_filtered_by_decoded_audio(self):
        self.state.config = replace(self.config, platforms=("xiaohongshu",))
        from pipelines.video_intake.providers.xiaohongshu import parse_xhs_search_payload

        # 实测搜索卡只有 display_title，无 desc、播放流和时长。
        cards = [{"id": key, "note_card": {"type": "video", "display_title": label}}
                 for key, label in (("short", "Rainy75 开箱"), ("valid", "Rainy75 打字音"))]
        hits = parse_xhs_search_payload({"data": {"items": cards}})
        fetch = self.media.fetch

        def short_clip(c, directory):
            audio = fetch(c, directory)
            return replace(audio, duration_sec=15) if c.source_id == "short" else audio

        self.media.fetch = short_clip
        self.runner(Provider("xiaohongshu", hits)).run(self.one)
        self.assertEqual(self.state.counts("KM0001"), {"typing": 1})
        self.assertEqual(self.media.fetches.count(hits[0].key), 1)
        self.assertFalse((self.config.asset_dir(*hits[0].key) / "audio.wav").exists())
        self.assertFalse(self.config.asset_dir(*hits[0].key).exists())
        self.assertEqual(verify(self.state, decode), [])

    def test_dedup_same_normalized_title_per_product_including_reopen_and_link(self):
        first = candidate("a", "Rainy75 vs Crush80")
        reupload = candidate("b", "ＲＡＩＮＹ 75，VS Crush_80！")
        self.runner(Provider("bilibili", [first, reupload])).run(self.one)
        self.assertEqual(self.media.fetches, [first.key])
        with IntakeState(self.config) as reopened:
            runner = Runner(reopened, self.catalog, providers={"bilibili": Provider("bilibili", [reupload])},
                            downloader=self.media, transcriber=self.media, ocr=self.media)
            runner.run(self.catalog[:2])
            self.assertEqual(self.media.fetches, [first.key, reupload.key])
            self.assertFalse(reopened.link(reupload.key, "KM0001"))
            self.assertEqual(verify(reopened, decode), [])

    def test_single_product_duplicate_is_rejected_across_platforms_and_verified(self):
        self.state.config = replace(self.config, platforms=PLATFORMS)
        first = candidate("first", "Rainy75 评测")
        other = candidate("other", "ＲＡＩＮＹ-75 评测！", "douyin")
        third = candidate("third", "Rainy75 拆解", "douyin")
        self.runner(Provider("bilibili", [first]), Provider("douyin", [other, third])).run(self.one)
        self.assertCountEqual(self.media.fetches, [first.key, third.key])
        meta = RawMeta.from_json(self.state.asset(third.key)["meta_json"])
        with self.state.transaction() as db:
            self.state._publish(db, replace(meta, title=other.title))
        self.assertTrue(any("同款标题重复" in err for err in verify(self.state, decode)))

    def test_default_network_stage_leaves_other_platform_ocr_for_explicit_retry(self):
        self.state.config = replace(self.config, platforms=("xiaohongshu",))
        comp = candidate("x", "Rainy75 横评", "xiaohongshu")
        self.runner(Provider("xiaohongshu", [comp])).run(self.one, "fetch")
        (self.config.asset_dir(*comp.key) / "ocr.mp4").unlink()
        self.state.config = self.config
        self.runner().run(self.one)
        self.assertEqual(self.state.asset(comp.key)["ocr_status"], "needs_video")
        self.assertEqual(self.media.videos, [comp.key])
        self.state.config = replace(self.config, platforms=("xiaohongshu",))
        self.runner(Provider("xiaohongshu", [])).run(self.one)
        self.assertEqual(self.media.videos, [comp.key, comp.key])
        self.assertEqual(verify(self.state, decode), [])

    def test_typing_prefers_new_switches_across_queries_and_runs_then_fills(self):
        self.state.config = replace(self.config, typing_target=4)
        first = candidate("first", "Rainy75 雪墨轴 打字音")
        self.runner(Provider("bilibili", [first])).run(self.one)
        same = [candidate(f"same{i}", f"Rainy75 雪墨轴 打字音 {i}") for i in range(4)]
        new = candidate("new", "Rainy75 秘银 打字音", tags=["灰木轴", "雪墨轴"])
        other = candidate("other", "Rainy75 试打", pinned_comment="公主轴 电泳白")
        def response(q):
            return [new, other] if "sound test" in q else same
        self.runner(Provider("bilibili", response)).run(self.one)
        self.assertCountEqual(self.media.fetches, [first.key, new.key, other.key, same[0].key])
        meta = RawMeta.from_json(self.state.asset(other.key)["meta_json"])
        self.assertEqual((meta.switch_hints, meta.color_hints), (["公主轴"], ["电泳白"]))
        self.assertEqual(meta.schema_version, "v3.2")
        self.assertEqual(verify(self.state, decode), [])
        with self.state.transaction() as db:
            self.state._publish(db, replace(meta, color_hints=["黑透"]))
        self.assertTrue(verify(self.state, decode))

    def test_public_title_preserves_handle_and_key_word_but_no_credentials(self):
        title = "【@801】Rainy75 Key: 打字音"
        hit = candidate("public", title, author="private-alias")
        self.runner(Provider("bilibili", [hit])).run(self.one)
        meta = RawMeta.from_json(self.state.asset(hit.key)["meta_json"])
        self.assertEqual((meta.title, meta.author), (title, ""))
        self.assertEqual(self.state.cached("bilibili", "WOBKEY Rainy 75 评测")[0].title, title)
        self.assertEqual(verify(self.state, decode), [])
        self.state.cache("bilibili", "private", [replace(hit, title="Rainy75 SESSDATA=private-value")])
        self.assertNotIn("private-value", self.state.cached("bilibili", "private")[0].title)

    def test_match_must_survive_archiving_before_download(self):
        hit = candidate("link", "F108 评测", description="https://example.invalid/狼蛛")
        self.runner(Provider("bilibili", [hit])).run([self.catalog[33]])
        self.assertEqual(self.media.fetches, [])

    def test_typing_priority_uses_enriched_hints_when_search_cards_have_none(self):
        self.state.config = replace(self.config, typing_target=2)
        hits = [candidate(str(i), f"Rainy75 打字音 {i}") for i in range(3)]
        provider = Provider("bilibili", hits)
        provider.enrich = lambda c: replace(c, pinned_comment="公主轴" if c.source_id == "2" else "雪墨轴")
        self.runner(provider).run(self.one)
        self.assertCountEqual(self.media.fetches, [hits[0].key, hits[2].key])

    def test_full_review_bucket_allows_sound_card_reclassified_by_details(self):
        hits = [candidate(str(i), f"LEOBOG 冰魄轴 评测 {i}") for i in range(4)]
        sound = candidate("sound", "hi75+冰魄轴，这声音真的爱了")
        provider = Provider("bilibili", [*hits, sound])
        provider.enrich = lambda c: replace(c, tags=["打字音"])
        self.runner(provider).run([self.catalog[903]])
        self.assertEqual(self.state.counts("KM0904"), {"review": 4, "typing": 1})
        self.assertEqual(verify(self.state, decode), [])

    def test_v31_defaults_and_v32_roundtrip(self):
        hit = candidate("v31")
        self.runner(Provider("bilibili", [hit])).run(self.one)
        for data, cls in ((hit.to_dict(), Candidate),
                          (json.loads(self.state.asset(hit.key)["meta_json"]), RawMeta)):
            if cls is RawMeta:
                data["schema_version"] = "v3.1"
            for name in ("switch_hints", "color_hints"):
                data.pop(name, None)
            parsed = cls.from_dict(data)
            self.assertEqual((parsed.switch_hints, parsed.color_hints), ([], []))
            self.assertEqual(cls.from_json(parsed.to_json()), parsed)
            with self.assertRaises(ValueError):
                cls.from_dict(dict(data, color_hints=[1]))

    def test_archive_and_cache_strip_links_and_contact_data_from_free_text(self):
        link = "https://cdn.invalid/private-path"
        hit = candidate("safe", author="private-alias", description=f"轴体 {link}",
                        tags=["Rainy75", "@private-alias"], pinned_comment="private-alias@example.invalid",
                        chapters=[{"start_sec": 1, "end_sec": 2, "title": f"试听 {link}"}])
        self.runner(Provider("bilibili", [hit])).run(self.one)
        for data in (self.state.asset(hit.key)["meta_json"],
                     self.state.rows("SELECT results_json FROM search_cache")[0][0]):
            self.assertNotIn("private-", data)
            self.assertIn("轴体", data)
            self.assertIn("试听", data)
        self.assertNotIn("private-", sanitize_detail("failed " + link))
        self.assertEqual(verify(self.state, decode), [])

    def test_verify_checks_metadata_even_when_db_and_file_match(self):
        hit = candidate("safe")
        self.runner(Provider("bilibili", [hit])).run(self.one)
        meta = RawMeta.from_json(self.state.asset(hit.key)["meta_json"])
        meta.description = "https://cdn.invalid/untrusted-path"
        with self.state.transaction() as db:
            self.state._publish(db, meta)
        self.assertTrue(verify(self.state, decode))

    def test_verify_rejects_wrong_sibling_or_bucket_in_consistent_metadata(self):
        hit = candidate("model", "狼蛛 F87 Pro 评测")
        self.runner(Provider("bilibili", [hit])).run([self.catalog[30]])
        meta = RawMeta.from_json(self.state.asset(hit.key)["meta_json"])
        self.assertFalse(verify(self.state, decode))
        for wrong in ("狼蛛 F87 评测", "狼蛛 F87 Pro 打字音", "狼蛛 F87 Pro 合集"):
            with self.subTest(title=wrong), self.state.transaction() as db:
                self.state._publish(db, replace(meta, title=wrong))
                self.assertTrue(verify(self.state, decode))

    def test_verify_typing_without_text_requires_full_bgm_overlap_for_long_vad(self):
        item = candidate("tone", "Rainy75 打字音")
        self.runner(Provider("bilibili", [item])).run(self.one)
        directory = self.config.asset_dir(*item.key)
        path = directory / "voice.json"
        voice = VoiceInfo("fsmn-vad", 40, 0.05, 0.1, [[1, 3]], [[0, 4]])
        path.write_text(voice.to_json(), encoding="utf-8")
        self.assertEqual(verify(self.state, decode), [])
        (directory / "timeline.srt").write_bytes(b"stale")
        self.assertTrue(verify(self.state, decode))
        (directory / "timeline.srt").unlink()
        path.write_text(replace(voice, bgm_spans=[[2, 6]]).to_json(), encoding="utf-8")
        self.assertTrue(verify(self.state, decode))

    def test_verify_detects_corruption_without_rewriting_evidence(self):
        hit = candidate("audit", stream_url="https://cdn.test/?token=secret", xsec_token="secret")
        self.runner(Provider("bilibili", [hit])).run(self.one)
        directory = self.config.asset_dir(*hit.key)
        self.assertNotIn("secret", self.state.rows("SELECT results_json FROM search_cache")[0][0])
        self.assertFalse(verify(self.state, decode))
        for name, invalid in (("voice.json", b"{}"), ("timeline.srt", b""),
                              ("meta.json", b"{}"), ("audio.wav", b"broken")):
            path = directory / name
            data = path.read_bytes()
            path.write_bytes(invalid)
            self.assertTrue(verify(self.state, decode), name)
            path.write_bytes(data)
        with patch("pipelines.video_intake.download.verify_audio", side_effect=ValueError("decode")):
            self.assertEqual(self.cli("--verify"), 1)
        problems = self.index / "issues.jsonl"
        problems.write_text('{"detail":"Cookie: leaking"}\n', "utf-8")
        self.assertTrue(verify(self.state, decode))
        self.assertIn("leaking", problems.read_text("utf-8"))

    def test_schema_round_trip_and_rejected_invalid_payloads(self):
        voice = VoiceInfo("vad", 10, .2, .1, [[0, 2]], [[1, 2]])
        self.assertEqual(VoiceInfo.from_json(voice.to_json()), voice)
        for change in ({"voice_spans": [[0, 2], [1, 3]]}, {"duration_sec": 0}, {"bgm_ratio": 1.1},
                       {"bgm_spans": [[9, 11]]}, {"engine": ""}):
            with self.assertRaises(ValueError):
                VoiceInfo.from_dict(dict(voice.to_dict(), **change))
        for sid in ("../unsafe", "CON", "", "a:b"):
            with self.assertRaises(ValueError):
                candidate(sid)

    def test_recovery_retries_same_query_caps_cooldown_and_resets_after_success(self):
        self.state.config = replace(self.config, risk_threshold=1, cooldown=10,
                                    max_circuit_recoveries=3, max_cooldown=25)

        def search(query):
            # 首词连续熔断三次后成功，第二个词再熔断时应从首次冷却重新计数。
            if len(provider.queries) in (1, 2, 3, 5):
                raise RiskControlError("v_voucher")
            return []

        provider = Provider("bilibili", search)
        runner = self.runner(provider)
        delays = []
        runner.sleep = delays.append
        with redirect_stdout(io.StringIO()):
            runner.run(self.catalog[:3], "fetch", batch_size=3)
        self.assertFalse(runner.hard_blocked)
        self.assertEqual(provider.queries[:6], ["WOBKEY Rainy 75 评测"] * 4 + ["WOBKEY Rainy 75 拆解"] * 2)
        self.assertEqual([d for d in delays if d], [10, 20, 25, 10, 10])  # 最后一次为两遍之间的冷却。
        self.assertEqual(self.state.checkpoint_done_ids(["bilibili"]), {"KM0002", "KM0003"})
        self.assertFalse(any(i.code == ErrorCode.CIRCUIT for i in self.state.issues()))

    def test_full_selection_recovers_first_roundup_and_finishes_remaining_24_products(self):
        selected = video_products(self.catalog)
        with self.state.transaction() as db:
            db.executemany("INSERT INTO product_checkpoints VALUES(?,'bilibili','done',datetime('now'))",
                           [(p.product_id,) for p in selected[25:]])
        self.state.config = replace(self.config, risk_threshold=1, max_circuit_recoveries=1)
        roundup = "WOBKEY 键盘 横评"

        def search(query):
            if query == roundup and provider.queries.count(query) == 1:
                raise RiskControlError("v_voucher")
            return []

        provider = Provider("bilibili", search)
        runner = self.runner(provider)
        with redirect_stdout(io.StringIO()) as output:
            runner.run(selected, "fetch", resume=True, batch_size=25)
        self.assertIn("跳过 951 款已覆盖或已完成商品，待采集 25 款", output.getvalue())
        self.assertEqual(provider.queries.count(roundup), 2)
        self.assertFalse(any(i.code == ErrorCode.CIRCUIT for i in self.state.issues()))
        self.assertEqual(self.state.resumable_products(selected, self.config.platforms), self.one)

    def test_retry_search_success_cannot_mask_repeated_roundup_detail_risk(self):
        self.state.config = replace(self.config, risk_threshold=1, max_circuit_recoveries=1)
        term = "WOBKEY Rainy 75 评测"

        def search(query):
            # 第一遍零命中。第二遍重搜成功后，只有查详情的请求一直失败。
            if query == term and 2 <= provider.queries.count(term) <= 4:
                return [candidate("roundup", "WOBKEY 三款键盘横评")]
            return []

        def blocked(hit):
            raise RiskControlError("v_voucher")

        provider = Provider("bilibili", search)
        provider.enrich = blocked
        runner = self.runner(provider)
        with redirect_stdout(io.StringIO()):
            runner.run(self.one, "fetch")
        self.assertTrue(runner.hard_blocked)
        self.assertEqual(provider.queries.count(term), 2)
        self.assertEqual(sum(i.code == ErrorCode.RISK for i in self.state.issues()), 2)

    def test_douyin_roundup_detail_risk_exhausts_recovery_despite_live_search_success(self):
        self.state.config = replace(self.config, platforms=("douyin",), risk_threshold=1,
                                    max_circuit_recoveries=1)
        hit = candidate("roundup", "WOBKEY 三款键盘横评", "douyin")
        # 第三次以后返回空结果，防止恢复次数回归时测试本身无限重试。
        provider = Provider("douyin", lambda q: [hit] if len(provider.queries) <= 3 else [])
        runner = self.runner(provider)
        # 现有品牌横评补查仅对 B 站开放，模拟抖音也需要联网查详情的情况。
        with (patch.object(runner.matcher, "brand_roundup", return_value=True),
              patch.object(provider, "enrich", side_effect=RiskControlError("风控")) as enrich,
              redirect_stdout(io.StringIO())):
            runner.run(self.one, "fetch")
        self.assertTrue(runner.hard_blocked)
        self.assertEqual(provider.queries, ["WOBKEY Rainy 75 评测"] * 2)
        self.assertEqual(enrich.call_count, 2)
        self.assertEqual(self.state.checkpoint_done_ids(["douyin"]), set())

    def test_detail_trip_does_not_suppress_same_single_video_on_recovery(self):
        self.state.config = replace(self.config, platforms=("xiaohongshu",), risk_threshold=1,
                                    max_circuit_recoveries=1)
        hit = candidate("same", platform="xiaohongshu")
        provider = Provider("xiaohongshu", lambda q: [hit] if len(provider.queries) <= 3 else [])
        runner = self.runner(provider)
        with (patch.object(provider, "enrich", side_effect=RiskControlError("风控")) as enrich,
              redirect_stdout(io.StringIO())):
            runner.run(self.one, "fetch")
        self.assertTrue(runner.hard_blocked)
        self.assertEqual(len(provider.queries), 2)
        self.assertEqual(enrich.call_count, 2)
        self.assertEqual(self.media.fetches, [])

    def test_cached_query_needs_live_detail_success_to_reset_recovery_budget(self):
        self.state.config = replace(self.config, risk_threshold=1, max_circuit_recoveries=1)
        provider = Provider("bilibili", [candidate("other", "Crush80 评测")])
        runner = self.runner(provider)
        runner.expired, runner.searched = set(), set()
        worker = FetchWorker(runner, 1, None, None)
        worker.providers = runner.providers
        term = "WOBKEY 键盘 横评"
        args = (self.one[0], "bilibili", term, "review", {})
        self.assertTrue(worker._run_query(*args))
        worker.breakers["bilibili"].risk()
        with redirect_stdout(io.StringIO()):
            self.assertTrue(worker._run_query(*args))
        self.assertEqual(worker.consecutive_recoveries, 1)
        self.state.cache("bilibili", term, [candidate("roundup", "WOBKEY 三款键盘横评")])
        with patch.object(provider, "enrich", wraps=provider.enrich) as enrich:
            self.assertTrue(worker._run_query(*args))
        enrich.assert_called_once()
        self.assertEqual(provider.queries, [term])
        self.assertEqual(worker.consecutive_recoveries, 0)

    def test_shared_download_risk_keeps_all_affected_products_resumable(self):
        shared = candidate("shared", "Rainy75 与 Crush80 对比")
        self.media.faults = {"shared": [RiskControlError("412")]}
        products = self.catalog[:2]
        self.runner(Provider("bilibili", [shared])).run(products, "fetch")
        self.assertEqual(self.media.fetches, [shared.key])
        self.assertEqual(self.state.resumable_products(products, self.config.platforms), products)

    def test_persistent_risk_saves_progress_without_skipping_rest_of_batch(self):
        self.state.config = replace(self.config, risk_threshold=1, cooldown=10, max_circuit_recoveries=2)

        def blocked(query):
            raise RiskControlError("v_voucher")

        provider = Provider("bilibili", blocked)
        runner = self.runner(provider)
        delays = []
        runner.sleep = delays.append
        with redirect_stdout(io.StringIO()) as output:
            coverage = runner.run(self.catalog[:4], batch_size=2)
        self.assertTrue(runner.hard_blocked)
        self.assertIn("--resume", output.getvalue())
        self.assertEqual(provider.queries, ["WOBKEY Rainy 75 评测"] * 3)
        self.assertEqual([d for d in delays if d], [10, 20])
        self.assertEqual([r[0] for r in self.state.rows("SELECT passes_completed FROM runs")], [1])
        self.assertEqual(self.read("coverage.json"), coverage)
        self.assertEqual(self.read("issue_summary.json")["passes_completed"], 1)
        self.assertEqual([(i.product_id, i.code) for i in self.state.issues()], [("KM0001", ErrorCode.RISK)] * 3)
        self.assertEqual(self.state.checkpoint_done_ids(["bilibili"]), set())

        provider.response = []
        with redirect_stdout(io.StringIO()):
            runner.run(self.catalog[:4], "fetch", batch_size=2, resume=True)
        self.assertFalse(runner.hard_blocked)
        self.assertEqual(self.state.checkpoint_done_ids(["bilibili"]), {p.product_id for p in self.catalog[:4]})

    def test_circuit_recovery_does_not_pause_other_available_platforms(self):
        self.state.config = replace(self.config, platforms=("bilibili", "douyin"), risk_threshold=1,
                                    cooldown=10, max_circuit_recoveries=1)

        def blocked(query):
            raise RiskControlError("v_voucher")

        bili, douyin = Provider("bilibili", blocked), Provider("douyin", [])
        runner = self.runner(bili, douyin)
        delays = []
        runner.sleep = delays.append
        runner.run(self.catalog[:2], "fetch")
        self.assertFalse(runner.hard_blocked)
        self.assertEqual(len(bili.queries), 2)
        self.assertEqual([d for d in delays if d], [10])
        self.assertEqual(self.state.checkpoint_done_ids(["douyin"]), {"KM0001", "KM0002"})

    def test_nontripping_risk_scales_pacing_then_decays_after_ten_successes(self):
        self.state.config = replace(self.config, cooldown=750, risk_backoff=True,
                                    delays={"bilibili": (3, 6)}, delay_scale=2.0)

        def search(query):
            if len(provider.queries) in (2, 3):
                raise RiskControlError("v_voucher")
            return []

        provider = Provider("bilibili", search)
        runner = self.runner(provider)
        delays = []
        runner.sleep = delays.append
        with patch("pipelines.video_intake.runner.random.uniform", return_value=0) as uniform:
            runner.run(self.catalog[:3], "fetch")
        self.assertEqual([d for d in delays if d], [60, 120, 750])
        self.assertEqual([call.args for call in uniform.call_args_list[:13]],
                         [(6, 12), (9, 18)] + [(12, 24)] * 10 + [(10.5, 21)])

    def test_search_gap_counts_normal_pacing_and_elapsed_work_but_not_enrich(self):
        self.state.config = replace(self.config, platforms=("bilibili", "douyin"),
                                    delays={p: (2, 2) for p in PLATFORMS}, delay_scale=1.5,
                                    search_min_interval=12)
        waits = []
        elapsed_work = 0
        runner = Runner(self.state, self.catalog, sleep=waits.append,
                        monotonic=lambda: sum(waits) + elapsed_work)
        runner.expired = set()
        worker = FetchWorker(runner, 1, None, None)

        def call(stage, platform="bilibili"):
            return worker._call("KM0001", platform, stage, runner.monotonic)

        self.assertEqual(call("search"), 0)
        self.assertEqual(call("enrich"), 3)
        self.assertEqual(call("search", "douyin"), 3)
        self.assertEqual(call("search"), 12)
        self.assertEqual(waits, [3, 3, 6])
        self.assertEqual(call("download"), 12)
        elapsed_work += 25
        self.assertEqual(call("search"), 40)
        self.assertEqual(waits, [3, 3, 6, 3])

    def test_search_gap_scales_with_risk_and_survives_batches_until_new_run(self):
        self.state.config = replace(self.config, search_min_interval=12, risk_backoff=True)
        waits, starts = [], []

        def search(query):
            starts.append(sum(waits))
            if len(starts) == 1:
                raise RiskControlError("风控")
            return []

        runner = Runner(self.state, self.catalog, providers={"bilibili": Provider("bilibili", search)},
                        sleep=waits.append, monotonic=lambda: sum(waits))
        with redirect_stdout(io.StringIO()):
            runner.run(self.catalog[:2], "fetch", batch_size=1)
            self.assertEqual(starts[:2], [0, 18])
            self.assertTrue(all(b - a >= 12 for a, b in zip(starts, starts[1:])))
            starts.clear()
            waits.clear()
            runner.run(self.one, "fetch")
            self.assertEqual(starts[0], 0)

    def test_bilibili_roundup_cache_spans_batches_but_not_runs(self):
        provider = Provider("bilibili", [])
        runner = self.runner(provider)
        for run_no in (1, 2):
            with redirect_stdout(io.StringIO()):
                runner.run(self.catalog[:2], "fetch", batch_size=1)
            for query in ("WOBKEY 键盘 横评", "WOBKEY 键盘 打字音合集"):
                self.assertEqual(provider.queries.count(query), run_no)
                self.assertEqual({i.product_id for i in self.state.issues() if i.query == query},
                                 {"KM0001", "KM0002"})
