"""只读环境诊断。真实读取临时模型、Netscape Cookie 和本地文件。"""
from contextlib import redirect_stderr, redirect_stdout
from importlib import metadata
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from pipelines.video_intake.__main__ import main
from pipelines.video_intake.browser import BrowserSession, LOGIN_URLS, export_cookies
from pipelines.video_intake.config import IntakeConfig


class CheckEnvTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.config = IntakeConfig(root=Path(directory) / "intake")

    def test_stdlib_without_packages_lists_failures_and_creates_nothing(self):
        result = subprocess.run(
            [sys.executable, "-E", "-B", "-S", "-X", "utf8", "-m", "pipelines.video_intake",
             "--check-env", "--root", str(self.config.root)],
            capture_output=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        for label in ("Python", "torch", "CUDA", "ffmpeg", "yt_dlp", "playwright", "bilibili_api",
                      "httpx", "f2", "funasr", "modelscope", "rapidocr_onnxruntime", "Chromium",
                      "seaco-paraformer", "fsmn-vad", "ct-punc", "--login"):
            self.assertIn(label, result.stdout)
        self.assertFalse(self.config.root.exists())

    def _installed(self):
        resources = {
            "seaco-paraformer": ("am.mvn", "seg_dict", "tokens.json"),
            "fsmn-vad": ("am.mvn",),
            "ct-punc": ("jieba_usr_dict", "tokens.json"),
        }
        for name, extras in resources.items():
            model = self.config.root / "models" / name
            model.mkdir(parents=True)
            for filename in ("config.yaml", "model.pt", *extras):
                (model / filename).write_bytes(b"fixture")
        self.enterContext(patch.object(metadata, "version", return_value="1.0"))
        self.enterContext(patch("pipelines.video_intake.report._cuda_info", return_value="RTX 3070 Ti"))
        self.enterContext(patch("pipelines.video_intake.report._chromium_path", return_value=Path(sys.executable)))
        self.enterContext(patch("pipelines.video_intake.download.resolve_ffmpeg", return_value=sys.executable))

    def _check(self, expected):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["--check-env", "--root", str(self.config.root)]), expected, output.getvalue())
        return output.getvalue()

    def test_pending_login_is_advisory(self):
        self._installed()
        output = self._check(0)
        self.assertIn("RTX 3070 Ti", output)
        self.assertIn("主平台 bilibili 待执行 --login", output)
        for platform in ("douyin", "xiaohongshu"):
            self.assertIn(f"可选补漏 {platform} 待执行 --login --platforms {platform}", output)
        self.assertEqual([p.name for p in self.config.root.iterdir()], ["models"])

    def test_cli_login_visits_only_selected_platforms_in_order(self):
        for argv, expected in (([], ["bilibili"]), (["--platforms", "xiaohongshu", "douyin"],
                                                    ["xiaohongshu", "douyin"])):
            with self.subTest(argv=argv), patch.object(BrowserSession, "_open") as opened, \
                    patch("builtins.input"), patch("pipelines.video_intake.browser.export_cookies") as export:
                page = AsyncMock()
                opened.return_value.new_page.return_value = page
                self.assertEqual(main(["--login", "--root", str(self.config.root), *argv]), 0)
                self.assertEqual([call.args[0] for call in page.goto.await_args_list],
                                 [LOGIN_URLS[p] for p in expected])
                self.assertEqual([call.args[1] for call in export.call_args_list], expected)

    def test_cli_passes_platforms_and_distinguishes_new_downloads_from_report(self):
        args = ["--root", str(self.config.root)]
        output = io.StringIO()
        with redirect_stdout(output), patch("pipelines.video_intake.__main__.Runner") as runner:
            runner.return_value.run.return_value = {
                "fetched_assets": 2, "completed_assets": 2,
                "pilot": {"covered_products": 1}, "full": {"covered_products": 1},
            }
            self.assertEqual(main([*args, "--ids", "KM0001", "--platforms", "xiaohongshu"]), 0)
            self.assertEqual(runner.call_args.args[0].config.platforms, ("xiaohongshu",))
        self.assertIn("本次新增下载 2 条", output.getvalue())
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main([*args, "--report"]), 0)
        self.assertNotIn("本次新增下载", output.getvalue())
        self.assertIn("累计下载 0 条", output.getvalue())
        for values in ([], ["unknown"]):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main([*args, "--ids", "KM0001", "--platforms", *values])

    def test_cookie_files_are_checked_without_printing_secrets_or_changing_state(self):
        self._installed()
        for platform, name, expiry in (("bilibili", "SESSDATA", 0), ("douyin", "sessionid", 1),
                                       ("xiaohongshu", "visitor", 0)):
            export_cookies(self.config, platform, [{
                "domain": f".{platform}.com", "httpOnly": True, "name": name,
                "value": "private-value", "expires": expiry,
            }])
        self.config.index_dir.mkdir()
        db = self.config.index_dir / "intake.db"
        db.write_bytes(b"unchanged")
        output = self._check(0)
        self.assertIn("bilibili 已有 Cookie", output)
        self.assertIn("douyin 待执行 --login", output)
        self.assertIn("xiaohongshu 待执行 --login", output)
        self.assertNotIn("private-value", output)
        self.assertEqual(db.read_bytes(), b"unchanged")
        self.assertFalse(self.config.profile_dir.exists())
        bad = self.config.cookie_file("bilibili")
        bad.write_text("# Netscape HTTP Cookie File\ninvalid-private-value\n", encoding="utf-8")
        errors = io.StringIO()
        with redirect_stderr(errors):
            output = self._check(0)
        self.assertIn("bilibili 待执行 --login", output)
        self.assertNotIn("private-value", output + errors.getvalue())

    def test_missing_or_empty_model_files_fail_even_if_metadata_exists(self):
        self._installed()
        models = self.config.root / "models"
        (models / "ct-punc" / "model.pt").write_bytes(b"")
        (models / "fsmn-vad" / "config.yaml").unlink()
        output = self._check(1)
        for name in ("ct-punc", "fsmn-vad"):
            self.assertIn(f"[失败] 模型 {models / name}", output)

    def test_incomplete_tokenizer_cache_reports_missing_resource(self):
        self._installed()
        (self.config.root / "models" / "seaco-paraformer" / "tokens.json").unlink()
        self.assertIn("tokens.json", self._check(1))

    def test_missing_package_gpu_and_binaries_are_individually_fatal(self):
        self._installed()

        def version(package):
            if package == "f2":
                raise metadata.PackageNotFoundError(package)
            return "1.0"

        with patch.object(metadata, "version", version):
            self.assertIn("[失败] f2", self._check(1))
        with patch("pipelines.video_intake.report._cuda_info", side_effect=RuntimeError("CUDA 不可用")):
            self.assertIn("CUDA 不可用", self._check(1))
        with patch("pipelines.video_intake.report._chromium_path", return_value=self.config.root / "missing"):
            self.assertIn("Chromium", self._check(1))
        with patch("pipelines.video_intake.download.resolve_ffmpeg", side_effect=ImportError):
            self.assertIn("ffmpeg", self._check(1))
