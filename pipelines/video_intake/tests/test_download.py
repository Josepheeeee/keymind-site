"""媒体适配器的离线契约测试，无需外部命令或网络。"""
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request

from pipelines.video_intake import download
from pipelines.video_intake.config import IntakeConfig
from pipelines.video_intake.providers.base import CookieExpiredError, RiskControlError
from pipelines.video_intake.schemas import Candidate


class DownloadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.raw = self.root / "raw"
        self.config = IntakeConfig(root=self.root)
        self.downloader = download.Downloader(self.config)
        self.bili = Candidate("bilibili", "BV1example", "https://www.bilibili.com/video/BV1example?p=1", "评测")
        self.direct = Candidate("douyin", "dy_123", "https://www.douyin.com/video/123", "打字",
                                stream_url="https://media.example.org/video")
        self.xhs = Candidate("xiaohongshu", "xhs_a", "https://www.xiaohongshu.com/explore/a",
                             "标题", xsec_token="token-fixture")
        self.enterContext(patch.dict(os.environ, KEYMIND_XHS_DOWNLOADER=""))
        self.which = self.enterContext(patch.object(download.shutil, "which", return_value=None))
        self.find_spec = self.enterContext(patch("importlib.util.find_spec", return_value=None))
        self.enterContext(patch.object(download, "resolve_ffmpeg", return_value="ffmpeg"))
        self.process = self.enterContext(patch.object(download.subprocess, "run", side_effect=self.media_cli))
        self.build = self.enterContext(patch.object(download, "build_opener"))
        self.opener = self.build.return_value
        self.srt = "1\n00:00:01,000 --> 00:00:02,000\n评测\n\n"
        self.duration_us = 12340000

    def media_cli(self, command, **options):
        if "yt_dlp" in command:
            work = Path(options["cwd"])
            (work / "source.m4a").write_bytes(b"audio")
            if "--write-subs" in command:
                (work / "source.zh-Hans.srt").write_text(self.srt, encoding="utf-8")
        if "-c:a" in command or "-an" in command:
            Path(command[-1]).write_bytes(b"media")
        return subprocess.CompletedProcess(command, 0,
                                           f"out_time_us={self.duration_us}\nprogress=end\n",
                                           "  Stream #0:0(und): Audio: aac (LC), 48000 Hz, stereo, fltp\n")

    def commands(self):
        return [call.args[0] for call in self.process.call_args_list]

    def test_imageio_ffmpeg_input_stream_keeps_aac_instead_of_output_pcm(self):
        # FFmpeg 9.0.2，360p MP4 的第 0 路是视频。null 输出已经解码为 PCM。
        result = subprocess.CompletedProcess([], 0, "", (
            "  Stream #0:1[0x2](und): Audio: aac (LC) (mp4a / 0x6134706D), "
            "48000 Hz, stereo, fltp, 128 kb/s (default)\n"
            "Output #0, null, to 'pipe:':\n"
            "  Stream #0:0(und): Audio: pcm_s16le, 48000 Hz, stereo, s16, 1536 kb/s (default)\n"
        ))
        self.assertEqual(download._audio_info(result), ("aac", 48000, 2))
        result.stderr = result.stderr[result.stderr.index("Output #"):]
        with self.assertRaises(download.AudioCorruptError):
            download._audio_info(result)

    def test_original_bilibili_audio_and_cc(self):
        meta = self.downloader.fetch(self.bili, self.raw)
        self.assertEqual(meta.file, "audio.m4a")
        self.assertEqual((meta.codec, meta.channels, meta.sample_rate), ("aac", 2, 48000))
        self.assertAlmostEqual(meta.duration_sec, 12.34)
        self.assertTrue(meta.verified_decodable)
        self.assertEqual(meta.sha256, hashlib.sha256(b"audio").hexdigest())
        self.assertEqual((self.raw / "native.srt").read_text(encoding="utf-8"), self.srt)
        command = self.commands()[0]
        self.assertEqual(command[command.index("-f") + 1], "bestaudio/best")
        self.assertIn("--write-subs", command)
        self.assertEqual(command[command.index("--sub-format") + 1], "srt")
        self.assertTrue(all("-ar" not in c for c in self.commands()))
        self.assertFalse((self.raw / "ocr.mp4").exists())

    def test_bilibili_ocr_never_falls_back_to_high_resolution_or_audio(self):
        self.downloader.fetch_video(self.bili, self.raw)
        command = self.commands()[0]
        self.assertNotIn("--write-subs", command)
        self.assertTrue(all(fmt.startswith("bestvideo[") and "<=360]" in fmt
                            for fmt in command[command.index("-f") + 1].split("/")))

    def test_invalid_cc_and_corrupt_stream(self):
        self.srt = self.srt.replace("02,000", "50,000")
        self.downloader.fetch(self.bili, self.raw)
        self.assertFalse((self.raw / "native.srt").exists())
        self.duration_us = 0
        with self.assertRaises(download.AudioCorruptError):
            download.verify_audio(self.raw / "audio.m4a")
        self.process.side_effect = None
        self.process.return_value = subprocess.CompletedProcess([], 1, "", "decode error")
        with self.assertRaises(download.AudioCorruptError):
            download.verify_audio(self.raw / "audio.m4a")

    def test_failed_cc_request_does_not_block_audio(self):
        def fail_subtitle(command, **options):
            if "--write-subs" in command:
                return subprocess.CompletedProcess(command, 1, "", "ERROR: Unable to download subtitles")
            return self.media_cli(command, **options)

        self.process.side_effect = fail_subtitle
        meta = self.downloader.fetch(self.bili, self.raw)
        self.assertTrue(meta.verified_decodable)
        self.assertFalse((self.raw / "native.srt").exists())
        self.assertNotIn("--write-subs", self.commands()[1])

    def test_direct_lossless_extract_and_video_only_on_demand(self):
        def response(*args, **kwargs):
            body = io.BytesIO(b"stream")
            body.headers = {"Content-Type": "video/mp4"}
            return body
        self.opener.open.side_effect = response
        self.find_spec.return_value = object()
        self.downloader.fetch(self.direct, self.raw)
        copy = next(cmd for cmd in self.commands() if "-c:a" in cmd)
        self.assertIn("-vn", copy)
        self.assertEqual(copy[copy.index("-c:a") + 1], "copy")
        self.assertEqual(list(self.raw.iterdir()), [self.raw / "audio.m4a"])
        video = self.downloader.fetch_video(self.direct, self.raw)
        self.assertEqual(video, self.raw / "ocr.mp4")
        self.assertTrue(video.is_file())
        self.assertIn("360", " ".join(self.commands()[-1]))
        self.assertTrue(all("yt_dlp" not in c and "f2" not in c for c in self.commands()))
        self.find_spec.assert_not_called()

    def test_f2_session_is_temporary_and_scoped_after_direct_failure(self):
        self.find_spec.return_value = object()
        self.opener.open.side_effect = HTTPError(self.direct.stream_url, 403, "expired", {}, None)
        self.config.runtime_dir.mkdir()
        cookies = self.config.cookie_file("douyin")
        cookies.write_text(
            "# Netscape HTTP Cookie File\n"
            "#HttpOnly_.douyin.com\tTRUE\t/\tTRUE\t0\tsessionid\tcookie-fixture\n"
            ".douyin.com\tTRUE\t/\tTRUE\t100\tstale\told\n"
            ".example.org\tTRUE\t/\tTRUE\t0\tother\twrong-domain\n", encoding="utf-8")

        def run(command, **options):
            if "f2" not in command:
                return self.media_cli(command, **options)
            self.assertEqual(command[:-1], [sys.executable, "-m", "f2", "dy", "-M", "one", "-c"])
            path = Path(command[-1])
            self.assertTrue(path.is_relative_to(self.config.runtime_dir))
            self.assertTrue(Path(options["cwd"]).is_relative_to(self.config.runtime_dir))
            self.assertEqual(options["stdin"], subprocess.DEVNULL)
            cfg = json.loads(path.read_text("utf-8"))["douyin"]
            self.assertEqual(cfg["cookie"], "sessionid=cookie-fixture")
            self.assertEqual(cfg["url"], self.direct.url)
            self.assertEqual((cfg["mode"], cfg["interval"], cfg["max_retries"]), ("one", "all", 1))
            for key in ("music", "cover", "desc", "lyric"):
                self.assertIs(cfg[key], False)
            folder = Path(cfg["path"]) / "douyin" / "one" / "author"
            folder.mkdir(parents=True)
            (folder / "123.mp4").write_bytes(b"video")
            (folder / "cover.jpg").write_bytes(b"cover")
            return subprocess.CompletedProcess(command, 0, "", "")

        self.process.side_effect = run
        self.downloader.fetch(self.direct, self.raw)
        self.find_spec.assert_called_once_with("f2")
        self.assertNotIn("yt_dlp", str(self.commands()))
        self.assertNotIn("cookie-fixture", str(self.commands()))
        self.assertEqual(list(self.config.runtime_dir.iterdir()), [cookies])
        self.assertEqual(list(self.raw.iterdir()), [self.raw / "audio.m4a"])

    def test_douyin_without_f2_uses_yt_dlp(self):
        self.downloader.fetch(replace(self.direct, stream_url=""), self.raw)
        self.find_spec.assert_called_once_with("f2")
        self.assertIn("yt_dlp", self.commands()[0])

    def test_f2_ordinary_failure_or_missing_output_uses_yt_dlp(self):
        self.find_spec.return_value = object()
        for status in (1, 0):
            with self.subTest(status=status):
                def run(command, **options):
                    if "f2" in command:
                        return subprocess.CompletedProcess(command, status, "", "no media")
                    return self.media_cli(command, **options)
                self.process.reset_mock()
                self.process.side_effect = run
                self.downloader.fetch(replace(self.direct, stream_url=""), self.raw)
                self.assertIn("f2", self.commands()[0])
                self.assertIn("yt_dlp", self.commands()[1])
                self.assertFalse(list(self.config.runtime_dir.iterdir()))

    def test_f2_timeout_checks_partial_output_before_fallback(self):
        self.find_spec.return_value = object()
        item = replace(self.direct, stream_url="")
        self.process.side_effect = subprocess.TimeoutExpired("f2", 30, output=b"HTTP 429")
        with self.assertRaises(RiskControlError):
            self.downloader.fetch(item, self.raw)
        self.process.assert_called_once()
        self.assertFalse(list(self.config.runtime_dir.iterdir()))

        def run(command, **options):
            if "f2" in command:
                raise subprocess.TimeoutExpired(command, 30)
            return self.media_cli(command, **options)

        self.process.reset_mock()
        self.process.side_effect = run
        self.downloader.fetch(item, self.raw)
        self.assertIn("f2", self.commands()[0])
        self.assertIn("yt_dlp", self.commands()[1])
        self.assertFalse(list(self.config.runtime_dir.iterdir()))

    def test_xhs_binary_uses_public_url_and_isolated_settings(self):
        self.config.runtime_dir.mkdir()
        cookies = self.config.cookie_file("xiaohongshu")
        cookies.write_text("# Netscape HTTP Cookie File\n"
                           ".xiaohongshu.com\tTRUE\t/\tTRUE\t0\tweb_session\tcookie-fixture\n", "utf-8")
        self.which.return_value = "path-xhs"
        for configured in ("configured-xhs", ""):
            with self.subTest(configured=configured):
                os.environ["KEYMIND_XHS_DOWNLOADER"] = configured
                self.process.reset_mock()

                def run(command, **options):
                    if command[0] != (configured or "path-xhs"):
                        return self.media_cli(command, **options)
                    self.assertEqual(command[command.index("--url") + 1], self.xhs.url)
                    settings = Path(command[command.index("--settings") + 1])
                    self.assertEqual(settings.name, "settings.json")
                    self.assertTrue(settings.is_relative_to(self.config.runtime_dir))
                    self.assertFalse(json.loads(settings.read_text("utf-8"))["cookie"])
                    folder = Path(command[command.index("--work_path") + 1]) / "Download"
                    folder.mkdir(parents=True)
                    (folder / "note.mp4").write_bytes(b"video")
                    return subprocess.CompletedProcess(command, 0, "", "")
                self.process.side_effect = run
                item = replace(self.xhs, url=self.xhs.url + "?xsec_token=embedded-fixture")
                self.downloader.fetch(item, self.raw)
                self.assertEqual(self.commands()[0][0], configured or "path-xhs")
                self.assertNotIn("fixture", str(self.commands()))
                self.assertNotIn("yt_dlp", str(self.commands()))
                self.assertEqual(list(self.config.runtime_dir.iterdir()), [cookies])
        self.which.assert_called_once_with("xhs-downloader")

    def test_xhs_nonrisk_failure_falls_back_with_token_only_on_stdin(self):
        os.environ["KEYMIND_XHS_DOWNLOADER"] = "configured-xhs"
        self.opener.open.side_effect = OSError("expired")
        def run(command, **options):
            if command[0] == "configured-xhs":
                return subprocess.CompletedProcess(command, 1, "", "no media")
            return self.media_cli(command, **options)
        self.process.side_effect = run
        self.downloader.fetch(replace(self.xhs, stream_url="https://media.example.org/x"), self.raw)
        self.assertEqual(self.commands()[0][0], "configured-xhs")
        self.assertIn("yt_dlp", self.commands()[1])
        self.assertNotIn("token-fixture", str(self.commands()))
        self.assertIn("xsec_token=token-fixture", self.process.call_args_list[1].kwargs["input"])

    def test_platform_risk_and_cookie_errors_stop_before_yt_dlp(self):
        self.find_spec.return_value = object()
        os.environ["KEYMIND_XHS_DOWNLOADER"] = "configured-xhs"
        for item in (replace(self.direct, stream_url=""), self.xhs):
            for status, out, err, error in (
                    (0, "status code: 471", "", RiskControlError),
                    (1, "", "HTTP Error 429", RiskControlError),
                    (1, "", "Client error '461 ' for url", RiskControlError),
                    (1, "", "Cookie 已失效", CookieExpiredError),
                    (0, "请先登录", "", CookieExpiredError)):
                with self.subTest(platform=item.platform, out=out, err=err):
                    self.process.reset_mock()
                    self.process.side_effect = None
                    self.process.return_value = subprocess.CompletedProcess([], status, out, err + " private")
                    with self.assertRaises(error) as raised:
                        self.downloader.fetch(item, self.raw)
                    self.assertNotIn("private", str(raised.exception))
                    self.process.assert_called_once()
                    self.assertNotIn("yt_dlp", self.commands()[0])
                    self.assertFalse(list(self.config.runtime_dir.iterdir()))
                    self.assertFalse(list(self.raw.iterdir()))

    def test_xhs_fallback_keeps_token_out_of_command_line(self):
        item = Candidate("xiaohongshu", "xhs_a", "https://www.xiaohongshu.com/explore/a", "标题",
                         stream_url="https://media.example.org/x", xsec_token="temporary-value")
        self.opener.open.side_effect = HTTPError(item.stream_url, 403, "expired", {}, None)
        self.downloader.fetch(item, self.raw)
        self.assertIn("yt_dlp", self.commands()[0])
        self.assertNotIn("temporary-value", str(self.commands()))
        self.assertIn("xsec_token=temporary-value", self.process.call_args_list[0].kwargs["input"])

    def test_opus_preserved_and_cookie_export_untouched(self):
        self.config.runtime_dir.mkdir()
        cookies = self.config.cookie_file("bilibili")
        cookies.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")

        def run(command, **options):
            if "yt_dlp" in command:
                work = Path(options["cwd"])
                cookie_file = work / command[command.index("--cookies") + 1]
                self.assertNotEqual(cookie_file.resolve(), cookies.resolve())
                self.assertTrue(cookie_file.resolve().is_relative_to(self.config.runtime_dir))
                cookie_file.write_text("# changed", encoding="utf-8")
                (work / "source.webm").write_bytes(b"webm")
                return subprocess.CompletedProcess(command, 0, "", "")
            result = self.media_cli(command, **options)
            result.stderr = "Stream #0:1: Audio: opus, 48000 Hz, 5.1(side), fltp\n"
            return result

        self.process.side_effect = run
        meta = self.downloader.fetch(self.bili, self.raw)
        self.assertEqual((meta.file, meta.codec, meta.channels), ("audio.opus", "opus", 6))
        self.assertEqual(cookies.read_text(encoding="utf-8"), "# Netscape HTTP Cookie File\n")
        self.assertEqual(list(self.raw.iterdir()), [self.raw / "audio.opus"])

    def test_session_cookie_is_scoped_and_zero_expiry_means_session(self):
        self.config.runtime_dir.mkdir()
        self.config.cookie_file("douyin").write_text(
            "# Netscape HTTP Cookie File\n"
            "#HttpOnly_.douyin.com\tTRUE\t/\tTRUE\t0\ttest\tfixture\n"
            ".douyin.com\tTRUE\t/\tTRUE\t100\tstale\tfixture\n", encoding="utf-8")
        self.opener.open.side_effect = HTTPError(self.direct.stream_url, 403, "expired", {}, None)
        self.downloader.fetch(self.direct, self.raw)
        jar = self.build.call_args.args[0].cookiejar
        platform = Request(self.direct.url)
        cdn = Request(self.direct.stream_url)
        jar.add_cookie_header(platform)
        jar.add_cookie_header(cdn)
        self.assertEqual(platform.get_header("Cookie"), "test=fixture")
        self.assertIsNone(cdn.get_header("Cookie"))

    def test_http_200_verification_wall_is_not_a_download(self):
        body = io.BytesIO(b'{"status_code": -352, "message": "captcha"}')
        body.headers = {"Content-Type": "application/json"}
        self.opener.open.return_value = body
        with self.assertRaises(RiskControlError):
            self.downloader.fetch(self.direct, self.raw)
        self.process.assert_not_called()

    def test_direct_403_challenge_or_login_stops_before_any_fallback(self):
        for reason, body, error in (
                ("Forbidden", b'{"message":"captcha required"}', RiskControlError),
                ("Forbidden", b'{"need_login":true}', CookieExpiredError),
                ("Login required", b"", CookieExpiredError)):
            with self.subTest(reason=reason, error=error):
                stream = io.BytesIO(body)
                self.opener.open.side_effect = HTTPError(self.direct.stream_url, 403, reason, {}, stream)
                with self.assertRaises(error):
                    self.downloader.fetch(self.direct, self.raw)
                self.assertTrue(stream.closed)
                self.process.assert_not_called()
                self.find_spec.assert_not_called()

    def test_mislabeled_direct_response_still_reports_verification_or_login(self):
        for payload, error in (
                (b'  {"verify_check":true}', RiskControlError),
                (b'<html>Login required</html>', CookieExpiredError),
                (b'{"verify_url":"","captcha":false,"need_login":true}', CookieExpiredError)):
            with self.subTest(error=error):
                body = io.BytesIO(payload)
                body.headers = {"Content-Type": "application/octet-stream"}
                self.opener.open.return_value = body
                with self.assertRaises(error):
                    self.downloader.fetch(self.direct, self.raw)
                self.process.assert_not_called()

    def test_yt_success_with_warning_does_not_publish_or_retry(self):
        for out, err, error in (
                ("", "WARNING: subtitles failed HTTP Error 412", RiskControlError),
                ("WARNING: captcha required", "", RiskControlError),
                ("", "WARNING: Login required", CookieExpiredError)):
            with self.subTest(out=out, err=err):
                def run(command, **options):
                    result = self.media_cli(command, **options)
                    if "yt_dlp" in command:
                        result.stdout, result.stderr = out, err
                    return result
                self.process.side_effect = run
                self.process.reset_mock()
                with self.assertRaises(error):
                    self.downloader.fetch(self.bili, self.raw)
                self.process.assert_called_once()
                self.assertEqual(list(self.raw.iterdir()), [])

    def test_yt_timeout_preserves_partial_risk_signal(self):
        self.process.side_effect = subprocess.TimeoutExpired("yt-dlp", 30, stderr=b"HTTP Error 429")
        with self.assertRaises(RiskControlError):
            self.downloader.fetch(self.bili, self.raw)
        self.process.assert_called_once()

    def test_tool_echo_of_video_title_does_not_mask_genuine_alerts(self):
        self.find_spec.return_value = object()
        item = replace(self.direct, stream_url="", title="机械轴滑块结构拆解")
        for warning in ("", "WARNING: 需要滑块验证"):
            with self.subTest(warning=warning):
                def run(command, **options):
                    if "f2" in command:
                        (Path(options["cwd"]) / "clip.mp4").write_bytes(b"video")
                        return subprocess.CompletedProcess(command, 0, "标题: " + item.title, warning)
                    return self.media_cli(command, **options)
                self.process.side_effect = run
                if warning:
                    with self.assertRaises(RiskControlError):
                        self.downloader.fetch(item, self.raw)
                else:
                    self.assertTrue(self.downloader.fetch(item, self.raw).verified_decodable)
                self.assertNotIn("yt_dlp", str(self.commands()))

    def test_risk_does_not_retry_or_fall_back(self):
        self.opener.open.side_effect = HTTPError(self.direct.stream_url, 429, "rate limit", {}, None)
        with self.assertRaises(RiskControlError):
            self.downloader.fetch(self.direct, self.raw)
        self.process.assert_not_called()
        self.assertFalse(any(self.raw.iterdir()))

    def test_yt_failure_is_sanitized(self):
        self.process.side_effect = None
        self.process.return_value = subprocess.CompletedProcess([], 1, "", "ERROR: HTTP Error 412: token=private")
        with self.assertRaises(RiskControlError) as raised:
            self.downloader.fetch(self.bili, self.raw)
        self.assertNotIn("private", str(raised.exception))
