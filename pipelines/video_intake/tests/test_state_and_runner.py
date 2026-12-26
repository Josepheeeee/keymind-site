"""只替换网络、模型和 FFmpeg 边界，使用真实队列、PCM 文件、SQLite 和 CLI。"""
from collections import Counter
from contextlib import redirect_stdout, redirect_stderr
from dataclasses import replace
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
from threading import Event, get_ident
import unittest
from unittest.mock import patch
import wave

from pipelines.video_intake.__main__ import main
from pipelines.video_intake.asr import format_srt
from pipelines.video_intake.catalog import load_catalog
from pipelines.video_intake.config import IntakeConfig, PLATFORMS
from pipelines.video_intake.download import AudioCorruptError
from pipelines.video_intake.providers.base import CookieExpiredError, RiskControlError, SearchParseError
from pipelines.video_intake.report import verify
from pipelines.video_intake.runner import CircuitBreaker, Runner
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
        self.asr_errors = 0

    def fetch(self, c, directory):
        self.threads["fetch"] = get_ident()
        self.fetches.append(c.key)
        if self.overlap and len(self.fetches) == 2:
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

    def test_bilibili_shared_empty_roundup_query_is_cached_per_run(self):
        provider = Provider("bilibili", [])
        query = "WOBKEY 键盘 横评"
        self.runner(provider).run(self.catalog[:2], "fetch")
        self.assertEqual(provider.queries.count(query), 1)
        self.assertEqual(self.state.cached("bilibili", query), [])
        self.assertEqual({issue.product_id for issue in self.state.issues()
                          if issue.query == query and issue.code == ErrorCode.ZERO},
                         {"KM0001", "KM0002"})

    def test_real_dual_queue_overlap_bucket_caps_and_repeat(self):
        self.media.overlap = True
        reviews = [candidate(f"r{i}") for i in range(6)]
        typing = [candidate(f"t{i}", "Rainy 75 打字音") for i in range(4)]
        provider = Provider("bilibili", [candidate("comp", "Rainy 75 合集"), *reviews, *typing])
        runner = self.runner(provider)
        coverage = runner.run(self.one)
        self.assertTrue(self.media.second_fetch.is_set())
        self.assertNotEqual(self.media.threads["fetch"], self.media.threads["gpu"])
        self.assertEqual(self.state.counts("KM0001", complete=True), {"review": 4, "typing": 2})
        self.assertEqual(self.state.under_quota(self.one), [])
        self.assertEqual(self.media.fetches, [c.key for c in reviews[:4] + typing[:2]])
        self.assertEqual(self.state.issues(), [])
        self.assertEqual(coverage["by_pass"], {"1": 6})
        self.assertEqual(coverage["pilot"]["covered_products"], 1)
        self.assertEqual(self.read("coverage.json"), runner.run(self.one))
        self.assertEqual(len(self.media.fetches), len(self.media.transcripts))
        self.assertEqual(len(self.media.fetches), 6)
        self.assertEqual(verify(self.state, decode), [])

    def test_pass_two_singles_displace_early_compilations(self):
        def response(q):
            if q == "Rainy75":
                return [candidate(f"new{i}") for i in range(4)]
            return [candidate("comp", "Rainy75 横评")]
        self.runner(Provider("bilibili", response)).run(self.one)
        self.assertEqual(self.media.fetches, [("bilibili", f"new{i}") for i in range(4)])
        self.assertEqual(self.state.deficits("KM0001"), {"review": 0, "typing": 2})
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
        hits = [candidate(x) for x in ("broken", "again", "timeout", "ok")]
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
        first, second = candidate("a"), candidate("b")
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
        reviews = [candidate(f"review{i}") for i in range(5)]
        self.state.config = replace(self.config, review_target=5)
        self.runner(Provider("bilibili", reviews)).run(self.one)
        self.state.config = replace(self.config, review_target=3, typing_target=3, max_per_product=6)
        typing = [candidate(f"typing{i}", "Rainy75 试打") for i in range(3)]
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
