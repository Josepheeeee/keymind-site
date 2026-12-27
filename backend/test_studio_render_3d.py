"""影棚批渲染回归。用内存 PNG 代替 WebGL，无需安装浏览器。"""

import base64
import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from functools import partial
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from backend.experimental_v3 import media_manifest as manifest
from backend.experimental_v3 import render_studio_3d as studio
from backend.experimental_v3.media_appearance import make_appearance
from backend.experimental_v3.topdown_ai import generate_ai_topdown


def frame(color="#557762"):
    image = Image.new("RGB", (160, 100), "#ffffff")
    if color:
        ImageDraw.Draw(image).rectangle((16, 28, 144, 72), color)
    data = io.BytesIO()
    image.save(data, "PNG")
    return data.getvalue()


def photo(background="white"):
    image = Image.new("RGB", (640, 400), background)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((80, 100, 559, 299), radius=8, fill="#181a1c")
    for y in range(108, 292, 31):
        for x in range(88, 552, 31):
            draw.rectangle((x, y, x + 27, y + 27), "#d4d8dc")
    return image


class StudioRenderTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.root / "studio"
        self.file = self.root / "manifest.json"
        entries = {}
        for model, color in (("KM0001", "白色"), ("KM0041", "白色"), ("KM0041", "黑色")):
            appearance = make_appearance({"layout_pct": 75}, color, model)
            row = manifest.new_entry(model, "键盘", model, color, appearance)
            row["updated_at"] = "原时间"
            entries[row["entry_key"]] = row
        self.first, self.second, self.last = entries
        manifest.save_manifest(self.root, {"entries": entries})

    def entries(self):
        return manifest.load_manifest(self.root)["entries"]

    def select_photo(self, image, *keys):
        data = io.BytesIO()
        image.save(data, "WEBP", lossless=True)
        sha = hashlib.sha256(data.getvalue()).hexdigest()
        (self.root / "photos" / f"{sha}.webp").write_bytes(data.getvalue())
        with manifest.edit_manifest(self.root) as current:
            for key in keys:
                current["entries"][key]["selected_photo_sha"] = sha

    def test_real_topdown_skips_chromium_and_deduplicates_legacy_and_new_entries(self):
        self.select_photo(photo("#fafafa"), self.first, self.second)
        with manifest.edit_manifest(self.root) as current:
            self.assertIsNone(current["entries"][self.first].pop("studio_source"))
        with patch.object(studio, "_studio_page") as browser, redirect_stdout(io.StringIO()) as output:
            studio.main(["--media-dir", str(self.root), "--limit", "2"])
        browser.assert_not_called()
        self.assertEqual(json.loads(output.getvalue()), dict(selected=2, rendered=2, stale=0))
        path, = self.folder.iterdir()
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        self.assertEqual(path.name, f"{digest}.webp")
        rows = self.entries()
        for key in (self.first, self.second):
            self.assertEqual(rows[key]["studio_source"], "real_topdown")
            self.assertEqual(rows[key]["studio_render_sha"], digest)
        with Image.open(path) as image:
            self.assertEqual((image.format, image.size), ("WEBP", (960, 600)))
            self.assertEqual(image.getpixel((0, 0)), (255, 255, 255))
            left, top, right, bottom = image.convert("L").point(lambda v: 255 if v < 180 else 0).getbbox()
            self.assertAlmostEqual(right - left, 960 * .84, delta=2)
            self.assertAlmostEqual((left + right) / 2, 480, delta=1)
            self.assertAlmostEqual((top + bottom) / 2, 300, delta=1)

    def test_ai_audit_atomic_webp_and_reselection_clear_derived_fields(self):
        self.select_photo(photo("#222222"), self.first)
        sha = self.entries()[self.first]["selected_photo_sha"]
        original = self.root / "photos" / f"{sha}.webp"
        png = io.BytesIO()
        photo().save(png, "PNG")
        generate = Mock(return_value=png.getvalue())
        generate.model = "offline/test"
        convert = partial(generate_ai_topdown, generator_fn=generate)
        with patch.object(studio, "atomic_write", wraps=manifest.atomic_write) as write:
            report = studio.render_entries(self.root, self.fail, limit=1, ai_topdown_fn=convert)
        write.assert_called_once()
        self.assertEqual(report, dict(selected=1, rendered=1, stale=0))
        entry = self.entries()[self.first]
        self.assertEqual((entry["studio_source"], entry["ai_topdown_model"]), ("ai_topdown", "offline/test"))
        self.assertEqual(entry["selected_photo_sha"], sha)
        self.assertEqual(entry["ai_topdown_source_sha"], sha)
        self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(), sha)
        with Image.open(self.folder / (entry["studio_render_sha"] + ".webp")) as image:
            self.assertEqual((image.format, image.size), ("WEBP", (960, 600)))
        manifest.set_selected_photo(entry, sha)
        self.assertTrue(entry["studio_render_sha"])
        manifest.set_selected_photo(entry, None)
        with manifest.edit_manifest(self.root) as data:
            data["entries"][self.first]["selected_photo_sha"] = "a" * 64
        for row in (entry, self.entries()[self.first]):
            for field in ("ai_topdown_source_sha", "ai_topdown_model", "studio_render_sha", "studio_source"):
                self.assertIsNone(row[field])

    def test_failed_qc_retries_once_and_never_writes_bad_images(self):
        self.select_photo(photo("#232323"), self.first)
        render = Mock(return_value=frame())
        for image in (photo("gray"), photo().rotate(10, fillcolor="white"), photo().resize((850, 400)),
                      photo().convert("L").point(lambda x: 0 if x < 245 else 255).convert("RGB")):
            data = io.BytesIO()
            image.save(data, "PNG")
            generator = Mock(return_value=data.getvalue())
            with self.assertLogs("backend.experimental_v3.topdown_ai"):
                studio.render_entries(self.root, render, limit=1, force=True,
                                      ai_topdown_fn=partial(generate_ai_topdown, generator_fn=generator))
            self.assertEqual(generator.call_count, 2)
            entry = self.entries()[self.first]
            self.assertEqual(entry["studio_source"], "render_3d")
            self.assertIsNone(entry["ai_topdown_source_sha"])
            self.assertIsNone(entry["ai_topdown_model"])
        self.assertEqual(render.call_count, 4)
        self.assertEqual(len(list(self.folder.iterdir())), 1)

    def test_preference_order_override_and_concurrent_preference_change(self):
        self.select_photo(photo(), self.first, self.second)
        self.select_photo(photo("gray"), self.last)
        with manifest.edit_manifest(self.root) as data:
            rows = data["entries"]
            rows[self.second]["studio_prefer"] = "ai_topdown"
            rows[self.last]["studio_prefer"] = "real_topdown"
        ai = Mock(return_value=(frame(), {"model": "offline"}))
        render = Mock(return_value=frame())
        studio.render_entries(self.root, render, ai_topdown_fn=ai)
        self.assertEqual([row["studio_source"] for row in self.entries().values()],
                         ["real_topdown", "ai_topdown", "render_3d"])
        with manifest.edit_manifest(self.root) as data:
            rows = data["entries"]
            rows[self.first]["studio_prefer"] = "render_3d"
            rows[self.second]["appearance_3d"]["manual_override"] = True
        studio.render_entries(self.root, render, ai_topdown_fn=ai, force=True)
        studio.render_entries(self.root, render, ai_topdown_fn=ai, force=True, prefer_real_topdown=False)
        ai.assert_called_once()
        self.assertEqual(render.call_count, 7)
        self.assertIsNone(self.entries()[self.second]["ai_topdown_source_sha"])

        def change(appearance):
            with manifest.edit_manifest(self.root) as data:
                data["entries"][self.first]["studio_prefer"] = "auto"
            return frame()

        report = studio.render_entries(self.root, change, limit=1, force=True)
        self.assertEqual(report, dict(selected=1, rendered=0, stale=1))

    def test_cli_requires_explicit_ai_opt_in_even_with_provider_and_model(self):
        self.select_photo(photo("gray"), self.first)
        args = ["--media-dir", str(self.root), "--limit", "1", "--force",
                "--ai-provider", "gemini", "--ai-model", "test"]
        with patch.object(studio, "_capture", return_value=frame()), patch.object(studio, "_studio_page"), \
                patch("backend.experimental_v3.topdown_ai.make_generator") as factory, redirect_stdout(io.StringIO()):
            studio.main(args)
            studio.main([*args, "--enable-ai-topdown", "--dry-run"])
            studio.main([*args, "--enable-ai-topdown", "--force-3d"])
            factory.assert_not_called()
            self.assertEqual(self.entries()[self.first]["studio_source"], "render_3d")
            image = io.BytesIO()
            photo().save(image, "PNG")
            factory.return_value.return_value = image.getvalue()
            studio.main([*args, "--enable-ai-topdown"])
            factory.assert_called_once_with(enabled=True, provider="gemini", model="test")
            factory.return_value.assert_called_once()
            self.assertEqual(self.entries()[self.first]["studio_source"], "ai_topdown")

    def test_unsuitable_photos_fall_back_to_3d(self):
        self.select_photo(photo().rotate(12, fillcolor="white"), self.first)
        self.select_photo(photo("#181a1d"), self.second)
        banner = photo()
        ImageDraw.Draw(banner).rectangle((120, 20, 520, 60), "red")
        self.select_photo(banner, self.last)
        render = Mock(return_value=frame())
        studio.render_entries(self.root, render)
        self.assertEqual(render.call_count, 3)
        for row in self.entries().values():
            self.assertEqual(row["studio_source"], "render_3d")

    def test_manual_override_and_force_3d_bypass_photo_and_honor_cli_size(self):
        self.select_photo(photo(), self.first, self.second)
        with manifest.edit_manifest(self.root) as current:
            current["entries"][self.first]["appearance_3d"]["manual_override"] = True
        args = ["--media-dir", str(self.root), "--limit", "2", "--width", "480", "--height", "300"]
        with patch.object(studio, "_studio_page"), patch.object(studio, "_capture", return_value=frame()) as capture, \
                redirect_stdout(io.StringIO()):
            studio.main(args)
            capture.assert_called_once()
            rows = self.entries()
            self.assertEqual(rows[self.first]["studio_source"], "render_3d")
            self.assertEqual(rows[self.second]["studio_source"], "real_topdown")
            with Image.open(self.folder / (rows[self.second]["studio_render_sha"] + ".webp")) as image:
                self.assertEqual(image.size, (480, 300))
            studio.main([*args, "--force", "--force-3d"])
            self.assertEqual(capture.call_count, 3)
            self.assertEqual(self.entries()[self.second]["studio_source"], "render_3d")

    def test_missing_photo_and_concurrent_reselection(self):
        with manifest.edit_manifest(self.root) as current:
            current["entries"][self.first]["selected_photo_sha"] = "a" * 64

        def render(appearance):
            with manifest.edit_manifest(self.root) as current:
                current["entries"][self.first]["selected_photo_sha"] = "b" * 64
            return frame()

        report = studio.render_entries(self.root, render, limit=1)
        self.assertEqual(report, dict(selected=1, rendered=0, stale=1))
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_invalid_photo_reference_and_damaged_file_fall_back_to_3d(self):
        photo().save(self.root / "outside.webp", lossless=True)
        sha = "a" * 64
        (self.root / "photos" / f"{sha}.webp").write_bytes(b"broken")
        with manifest.edit_manifest(self.root) as current:
            current["entries"][self.first]["selected_photo_sha"] = "../outside"
            current["entries"][self.second]["selected_photo_sha"] = sha
        render = Mock(return_value=frame())
        studio.render_entries(self.root, render, limit=2)
        self.assertEqual(render.call_count, 2)
        rows = self.entries()
        for key in (self.first, self.second):
            self.assertEqual(rows[key]["studio_source"], "render_3d")

    def test_webp_hash_atomic_write_and_content_dedup(self):
        with patch.object(studio, "atomic_write", wraps=manifest.atomic_write) as write:
            report = studio.render_entries(self.root, lambda appearance: frame(), limit=2)
        self.assertEqual(report["rendered"], 2)
        self.assertEqual(write.call_count, 1)
        path, = self.folder.iterdir()
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        self.assertEqual(path.name, f"{digest}.webp")
        with Image.open(path) as image:
            self.assertEqual((image.format, image.size), ("WEBP", (160, 100)))
            image.load()
        entries = self.entries()
        for key in (self.first, self.second):
            self.assertEqual(entries[key]["studio_render_sha"], digest)
            self.assertNotEqual(entries[key]["updated_at"], "原时间")
        self.assertIsNone(entries[self.last]["studio_render_sha"])

    def test_skip_filter_limit_repair_and_force(self):
        render = Mock(return_value=frame())
        studio.render_entries(self.root, render, model_id="KM0041", limit=1)
        before = self.entries()
        digest = before[self.second]["studio_render_sha"]
        self.assertTrue(digest)
        self.assertIsNone(before[self.first]["studio_render_sha"])
        self.assertIsNone(before[self.last]["studio_render_sha"])
        studio.render_entries(self.root, render, model_id="KM0041", limit=1)
        self.assertEqual(self.entries()[self.second], before[self.second])
        self.assertEqual(render.call_args.args, (before[self.last]["appearance_3d"],))
        studio.render_entries(self.root, render, model_id="KM0041")
        self.assertEqual(render.call_count, 2)
        path = self.folder / f"{digest}.webp"
        path.unlink()
        studio.render_entries(self.root, render, model_id="KM0041", limit=1)
        self.assertTrue(path.is_file())
        self.assertEqual(render.call_count, 3)
        render.return_value = frame("#ef8900")
        studio.render_entries(self.root, render, model_id="KM0041", force=True)
        self.assertEqual(render.call_count, 5)
        self.assertNotEqual(self.entries()[self.second]["studio_render_sha"], digest)

    def test_cli_dry_run_and_no_matches_need_no_browser(self):
        before = self.file.read_bytes()
        args = ["--media-dir", str(self.root), "--dist-dir", str(self.root / "missing")]
        with patch.object(studio, "_studio_page") as browser, redirect_stdout(io.StringIO()) as output:
            studio.main([*args, "--dry-run", "--model-id", "KM0041", "--limit", "1"])
            self.assertEqual(json.loads(output.getvalue())["selected"], 1)
            studio.main([*args, "--model-id", "absent"])
        browser.assert_not_called()
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_dry_run_does_not_create_lock_in_read_only_snapshot(self):
        snapshot = self.root / "snapshot"
        snapshot.mkdir()
        (snapshot / "manifest.json").write_bytes(self.file.read_bytes())
        report = studio.render_entries(snapshot, self.fail, dry_run=True)
        self.assertEqual(report, dict(selected=3, rendered=0, stale=0))
        self.assertEqual([path.name for path in snapshot.iterdir()], ["manifest.json"])

    def test_atomic_replace_failure_leaves_no_temp_file_or_manifest_change(self):
        before = self.file.read_bytes()
        with patch.object(manifest.os, "replace", side_effect=OSError("磁盘写入失败")), self.assertRaises(OSError):
            studio.render_entries(self.root, lambda appearance: frame(), limit=1)
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_missing_build_points_to_build_command(self):
        with redirect_stderr(io.StringIO()) as error, self.assertRaises(SystemExit):
            studio.main(["--media-dir", str(self.root), "--dist-dir", str(self.root)])
        self.assertIn("corepack pnpm --dir frontend build", error.getvalue())

    def test_corrupt_or_blank_frame_preserves_previous_manifest_and_webp(self):
        studio.render_entries(self.root, lambda appearance: frame(), limit=1)
        before = self.file.read_bytes()
        original, = self.folder.iterdir()
        data = original.read_bytes()
        for broken in (b"", b"broken", frame()[:64], frame(None), frame("#fefefe")):
            with self.subTest(size=len(broken)), self.assertRaises(ValueError):
                studio.render_entries(self.root, lambda appearance: broken, force=True, limit=1)
            self.assertEqual(self.file.read_bytes(), before)
            self.assertEqual(list(self.folder.iterdir()), [original])
            self.assertEqual(original.read_bytes(), data)

    def test_concurrent_edits_preserved_and_obsolete_results_skipped(self):
        def render(appearance):
            with manifest.edit_manifest(self.root) as current:
                rows = current["entries"]
                rows[self.first]["status"] = "reviewed"
                rows[self.second]["appearance_3d"]["case_color"] = "#fe8122"
                rows[self.last]["studio_render_sha"] = "a" * 64
            return frame()

        report = studio.render_entries(self.root, render)
        self.assertEqual(report, dict(selected=3, rendered=1, stale=2))
        rows = self.entries()
        self.assertEqual(rows[self.first]["status"], "reviewed")
        self.assertTrue(rows[self.first]["studio_render_sha"])
        self.assertIsNone(rows[self.second]["studio_render_sha"])
        self.assertEqual(rows[self.last]["studio_render_sha"], "a" * 64)

    def test_cli_default_supersampled_output_and_per_key_payload(self):
        with manifest.edit_manifest(self.root) as current:
            appearance = current["entries"][self.first]["appearance_3d"]
            appearance["key_colors"] = {"KC_SPC": "#c1bdb2", "KC_Q": "#1c2022"}
        with patch.object(studio, "_capture", return_value=frame()) as capture, \
                patch.object(studio, "_studio_page"), redirect_stdout(io.StringIO()):
            studio.main(["--media-dir", str(self.root), "--limit", "1"])
        _, sent, size = capture.call_args.args
        self.assertEqual(size, dict(width=960, height=600))
        self.assertEqual(sent["studio_bg"], "#ffffff")
        self.assertEqual(sent, appearance)

    def test_cli_reuses_page_and_checks_png_dimensions(self):
        payload = dict(dataUrl="data:image/png;base64," + base64.b64encode(frame()).decode(),
                       width=160, height=100, keyCount=80, layoutKind="75")
        args = ["--media-dir", str(self.root), "--width", "160", "--height", "100"]
        with patch.object(studio, "_studio_page") as browser, redirect_stdout(io.StringIO()):
            page = browser.return_value.__enter__.return_value
            page.evaluate.return_value = payload
            studio.main(args)
            browser.assert_called_once()
            self.assertEqual(page.evaluate.call_count, 3)
            self.assertEqual(page.evaluate.call_args.args[1]["size"], dict(width=160, height=100))
            before = self.file.read_bytes()
            page.evaluate.return_value = dict(payload, width=320)
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                studio.main([*args, "--width", "320", "--force"])
            self.assertEqual(self.file.read_bytes(), before)
            page.evaluate.return_value = dict(payload, fallback=True)
            with redirect_stderr(io.StringIO()) as warning:
                studio.main([*args, "--limit", "1", "--force"])
            self.assertIn("备用外观", warning.getvalue())


if __name__ == "__main__":
    unittest.main()
