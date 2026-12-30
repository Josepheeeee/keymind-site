"""本地键音与短视频复核服务。仅访问临时采集目录、回环 HTTP 和命令替身。"""
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stderr, redirect_stdout
import hashlib
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
from threading import Barrier, Event, Thread
import unittest
from unittest.mock import patch

from pipelines.video_intake import preview_server as preview
from pipelines.video_intake.config import IntakeConfig
from pipelines.video_intake.state import atomic_json


CLIP = {"platform": "bilibili", "source_id": "BV1test123", "file": "clip_01.wav"}
WAV = b"RIFF" + bytes(range(100))
MP4 = b"ftypmp42" + bytes(range(32))
WAV_URL = "/media/wav/bilibili/BV1test123/clip_01.wav"
MP4_URL = "/media/video/bilibili/BV1test123/clip_01.mp4"
ENSURE = "/api/ensure-video"
SHOWCASE = dict(CLIP, file="showcase_01.mp4")
SHOWCASE_URL = "/media/showcase/bilibili/BV1test123/showcase_01.mp4"
REVIEW = "/api/review"
EXPORT = "/api/reviews/export"
TYPING_REVIEW = dict(CLIP, kind="typing", status="approved")
SHOWCASE_REVIEW = dict(SHOWCASE, kind="showcase", status="flagged")


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def link_directory(link, target):
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError as exc:
        if getattr(exc, "winerror", None) != 1314:
            raise
        # Windows 非开发者模式下普通账户可创建目录联接，仍走真实的路径解析。
        import _winapi
        _winapi.CreateJunction(str(target), str(link))


def command_target(cmd, options):
    output = cmd[cmd.index("-o") + 1] if "yt_dlp" in cmd else cmd[-1]
    return Path(options.get("cwd", ".")) / output


def fake_run(cmd, **options):
    command_target(cmd, options).write_bytes(b"video" if "yt_dlp" in cmd else MP4)
    return subprocess.CompletedProcess(cmd, 0, "", "")


class PreviewServerTests(unittest.TestCase):
    def setUp(self):
        self.config = IntakeConfig(root=Path(self.enterContext(tempfile.TemporaryDirectory())))
        derived = self.config.derived_dir
        self.products = derived / "products"
        self.wav = self.config.clips_dir("bilibili", CLIP["source_id"]) / CLIP["file"]
        self.mp4 = derived / "video_clips" / "bilibili" / CLIP["source_id"] / "clip_01.mp4"
        self.showcase = derived / "showcase_clips" / "bilibili" / SHOWCASE["source_id"]
        self.ledger = derived / "index" / "preview_reviews.json"
        self.manifest = self.wav.with_name("clips.json")
        clip = dict(CLIP, start_sec=12.5, end_sec=17.0, duration_sec=4.5, sample_rate=44100,
                    channels=2, score=91.2, attributed_switch="雪顶可可",
                    attribution_status="single_switch", attribution_source="specs_backfill")
        write_json(self.manifest, {"clips": [clip]})
        self.wav.write_bytes(WAV)
        self.group = dict(variant_type="switch", variant_label="雪顶可可",
                          attribution_status="attributed", clips=[clip])
        write_json(self.products / "KM0001.json", {
            "product_id": "KM0001", "brand": "WOBKEY", "model": "Rainy 75", "category": "键盘",
            "sources": [{"platform": "bilibili", "source_id": CLIP["source_id"]}],
            "clips_by_variant": [self.group], "shared_specs": {"定位板": [{"value": "FR4"}]},
            "pros": [{"point": "声音干净"}],
        })

        self.enterContext(patch.object(preview, "resolve_ffmpeg", return_value="ffmpeg"))
        self.run = self.enterContext(patch.object(preview.subprocess, "run", side_effect=fake_run))
        # 即使有人把 subprocess.run 提前绑定为默认参数，也不能真的启动命令。
        self.enterContext(patch.object(subprocess, "Popen", side_effect=AssertionError("禁止外部命令")))
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), preview.make_handler(self.config)))
        self.server = server
        self.port = server.server_port
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def request(self, method, path, body=None, **headers):
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=5)) as client:
            client.request(method, path, body, headers)
            with client.getresponse() as response:
                return response.status, response.headers, response.read()

    def post(self, payload=CLIP, expected=200, **headers):
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        headers.setdefault("Content-Type", "application/json")
        status, _, body = self.request("POST", ENSURE, raw, **headers)
        self.assertEqual(status, expected, body)
        result = json.loads(body)
        self.assertEqual(result["ok"], expected == 200)
        if expected != 200:
            self.assertTrue(result["error"])
        return result

    def test_reject_non_loopback_before_binding(self):
        with patch("socketserver.TCPServer.__init__", side_effect=AssertionError("不能绑定")):
            for host in ("0.0.0.0", "::", "192.0.2.1", "localhost.example", ""):
                with self.subTest(host=host), self.assertRaises(ValueError):
                    preview.serve(self.config.root, host=host, port=0)

    def test_reject_foreign_host_and_cross_origin_post(self):
        self.assertEqual(self.request("GET", "/api/catalog", Host="foreign.example")[0], 403)
        for origin in ("https://foreign.example", "null", "http://127.0.0.1:1"):
            status, headers, body = self.request("POST", ENSURE, json.dumps(CLIP), Origin=origin,
                                                 **{"Content-Type": "application/json"})
            self.assertEqual(status, 403)
            self.assertEqual(headers["Connection"], "close")
            self.assertFalse(json.loads(body)["ok"])
        self.run.assert_not_called()

    def test_empty_directory(self):
        config = IntakeConfig(root=self.config.root / "empty")
        config.root.mkdir()
        data = preview.load_preview_catalog(config)
        self.assertEqual(data["products"], [])
        for field in ("total_products", "products_with_clips", "total_clips", "total_cached_videos"):
            self.assertEqual(data[field], 0)
        self.assertFalse(config.derived_dir.exists())

    def test_catalog_counts_playable_products_and_unique_files(self):
        board = dict(self.group, variant_type="host_board", variant_label="Rainy 75")
        write_json(self.products / "KM0002.json", {"product_id": "KM0002", "category": "轴体",
                   "model": "雪顶可可", "clips_by_variant": [board]})
        write_json(self.products / "KM0003.json", {"product_id": "KM0003", "model": "未切片"})
        status, _, body = self.request("GET", "/api/catalog")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertNotIn("root", data)
        self.assertEqual((data["total_products"], data["products_with_clips"]), (3, 2))
        self.assertEqual((data["total_clips"], data["total_cached_videos"]), (1, 0))
        keyboard, switch, empty = data["products"]
        self.assertEqual(keyboard["product_id"], "KM0001")
        self.assertEqual(keyboard["specs"]["shared"][0]["values"], ["FR4"])
        self.assertEqual(switch["clips_by_variant"][0]["variant_type"], "host_board")
        self.assertEqual(empty["clip_count"], 0)
        for product in (keyboard, switch):
            self.assertEqual((product["clip_count"], product["variant_count"]), (1, 1))
            self.assertEqual(product["cached_video_count"], 0)
            group, = product["clips_by_variant"]
            clip, = group["clips"]
            self.assertFalse(clip["has_video"])
            self.assertEqual(clip["wav_url"], WAV_URL)
            self.assertIn("t=12", clip["bili_url"])

    def test_catalog_skips_incomplete_batch_files_and_recovers(self):
        for i, bad in enumerate((b'{"model":', b"null", b"[]", b"\xff"), start=2):
            (self.products / f"KM{i:04}.json").write_bytes(bad)
        write_json(self.config.derived_dir / "index" / "derived_summary.json", [])
        data = preview.load_preview_catalog(self.config)
        self.assertEqual([p["product_id"] for p in data["products"]], ["KM0001"])
        self.assertEqual(data["total_clips"], 1)
        write_json(self.products / "KM0002.json", {"product_id": "KM0002", "model": "已写完"})
        self.assertEqual(preview.load_preview_catalog(self.config)["total_products"], 2)

    def test_partial_product_keeps_valid_groups_and_other_platform_wavs(self):
        source = self.config.clips_dir("douyin", "123")
        source.mkdir(parents=True)
        (source / CLIP["file"]).write_bytes(WAV)
        clip = dict(CLIP, platform="douyin", source_id="123", start_sec=None, score="待定")
        pending = dict(self.group, attribution_status="unattributed",
                       clips=[None, dict(clip, file="../clip_01.wav"), clip])
        write_json(self.products / "KM0002.json", {
            "product_id": "KM0002", "clips_by_variant": [None, {"clips": 1}, pending],
            "shared_specs": [], "variant_specs": [None], "pros": [{"point": []}],
        })
        status, _, body = self.request("GET", "/api/catalog")
        self.assertEqual(status, 200)
        product = json.loads(body)["products"][1]
        self.assertEqual((product["clip_count"], product["variant_count"]), (1, 0))
        item = product["clips_by_variant"][0]["clips"][0]
        self.assertEqual(item["bili_url"], "")
        self.assertEqual(self.request("GET", item["wav_url"])[2], WAV)
        self.post(clip, 400)
        self.run.assert_not_called()

    def test_missing_or_empty_wav_is_not_playable(self):
        self.wav.unlink()
        for state in ("missing", "empty"):
            with self.subTest(state=state):
                if state == "empty":
                    self.wav.touch()
                data = preview.load_preview_catalog(self.config)
                self.assertEqual(data["total_products"], 1)
                self.assertEqual(data["products_with_clips"], 0)
                self.assertEqual(data["total_clips"], 0)

    def test_empty_or_outdated_mp4_is_not_a_cache_hit(self):
        self.mp4.parent.mkdir(parents=True)
        self.mp4.touch()
        self.assertEqual(preview.load_preview_catalog(self.config)["total_cached_videos"], 0)
        self.mp4.write_bytes(MP4)
        os.utime(self.mp4, (100, 100))
        self.assertEqual(preview.load_preview_catalog(self.config)["total_cached_videos"], 0)
        self.assertFalse(self.post()["cached"])

    def test_media_get_head_and_single_ranges(self):
        self.mp4.parent.mkdir(parents=True)
        self.mp4.write_bytes(MP4)
        for url, content, mime in ((WAV_URL, WAV, "audio/wav"), (MP4_URL, MP4, "video/mp4")):
            size = len(content)
            for method in ("GET", "HEAD"):
                with self.subTest(url=url, method=method):
                    status, headers, body = self.request(method, url)
                    self.assertEqual(status, 200)
                    self.assertEqual(headers["Content-Type"], mime)
                    self.assertEqual(headers["Accept-Ranges"], "bytes")
                    self.assertEqual(int(headers["Content-Length"]), size)
                    self.assertEqual(body, content if method == "GET" else b"")
                for spec, start, end in (("0-15", 0, 15), ("0-", 0, size - 1), ("-4", size - 4, size - 1),
                                         ("13-", 13, size - 1), ("32-999", 32, size - 1)):
                    with self.subTest(url=url, method=method, spec=spec):
                        status, headers, body = self.request(method, url, Range=f"bytes={spec}")
                        self.assertEqual(status, 206)
                        self.assertEqual(headers["Content-Range"], f"bytes {start}-{end}/{size}")
                        self.assertEqual(int(headers["Content-Length"]), end - start + 1)
                        self.assertEqual(body, content[start:end + 1] if method == "GET" else b"")

    def test_invalid_ranges(self):
        for spec in ("104-", "8-4", "-0", "-", "abc-", "1", "1-2,4-5"):
            with self.subTest(spec=spec):
                status, headers, body = self.request("GET", WAV_URL, Range=f"bytes={spec}")
                self.assertEqual(status, 416)
                self.assertEqual(headers["Content-Range"], f"bytes */{len(WAV)}")
                self.assertEqual(body, b"")

    def test_media_invalid_paths_and_missing_files(self):
        for method, url in (("GET", WAV_URL), ("HEAD", MP4_URL)):
            base, filename = url.rsplit("/", 1)
            for path in (f"{base}/../{filename}", f"{base}/..%5C{filename}", f"{base}/%2e%2e%2f{filename}",
                         f"{base}/%252e%252e%252f{filename}", f"{url}%0a",
                         url.replace(CLIP["source_id"], "%2e%2e"), url.replace("bilibili", "..")):
                with self.subTest(method=method, path=path):
                    self.assertEqual(self.request(method, path)[0], 400)
        for path in (MP4_URL, WAV_URL.replace("01", "02")):
            self.assertEqual(self.request("GET", path)[0], 404)
        self.run.assert_not_called()

    def test_invalid_json_and_parameters(self):
        suffix = json.dumps(CLIP)[1:].encode()
        for invalid in (b"", b"{", b"\xff", b"x" * 8193, [], None, 1, {}, {"platform": "bilibili"},
                        b'{"file":"../", ' + suffix, b'{"extra":NaN, ' + suffix):
            with self.subTest(invalid=str(invalid)[:30]):
                self.post(invalid, 400)
        self.post(CLIP, 400, **{"Content-Type": "text/plain"})
        for field, bad_values in (
            ("platform", ("douyin", "xiaohongshu", "bilibili/", "..", 3)),
            ("source_id", ("BV1/..", r"BV1\123", "BV1%2f123", "BV1..", "notBV", 123, [])),
            ("file", ("../clip_01.wav", r"..\clip_01.wav", "%2e%2e%2fclip_01.wav", "clip_01.mp4",
                      "clip_01.wav\n", "clip_０１.wav", None)),
        ):
            for value in bad_values:
                with self.subTest(field=field, value=value):
                    self.post({**CLIP, field: value}, 400)
        self.run.assert_not_called()

    def test_ensure_requires_wav_and_matching_manifest_entry(self):
        self.post(dict(CLIP, file="clip_02.wav"), 404)
        self.wav.with_name("clip_02.wav").write_bytes(WAV)
        self.post(dict(CLIP, file="clip_02.wav"), 404)
        self.manifest.unlink()
        self.post(CLIP, 404)
        self.run.assert_not_called()

    def test_ensure_rejects_invalid_intervals_and_wrong_source_before_download(self):
        for start, end in ((-1, 3), (4, 4), (5, 4), (1, 3.9), (2, 7.1), ("1", 5), (0, None)):
            with self.subTest(start=start, end=end):
                write_json(self.manifest, {"clips": [dict(CLIP, start_sec=start, end_sec=end)]})
                self.post(CLIP, 400)
        write_json(self.manifest, {"source_id": "BVother", "clips": self.group["clips"]})
        self.post(CLIP, 400)
        self.run.assert_not_called()

    def test_recut_wav_before_mux_finishes_never_publishes_wrong_video(self):
        def finish_after_recut(cmd, **options):
            result = fake_run(cmd, **options)
            if "yt_dlp" not in cmd:
                replacement = self.wav.with_suffix(".new")
                replacement.write_bytes(WAV + b"new batch")
                replacement.replace(self.wav)
            return result

        original = dict(self.group["clips"][0], sha256=hashlib.sha256(WAV).hexdigest())
        write_json(self.manifest, {"clips": [original]})
        self.run.side_effect = finish_after_recut
        self.post(CLIP, 500)
        self.assertEqual(self.wav.read_bytes(), WAV + b"new batch")
        self.assertFalse(list(self.mp4.parent.glob("*")))
        self.run.side_effect = fake_run
        # 新 WAV 先于清单落盘，旧摘要不匹配时不能再下载。
        self.post(CLIP, 500)
        self.assertEqual(self.run.call_count, 2)
        updated = dict(original, sha256=hashlib.sha256(self.wav.read_bytes()).hexdigest())
        write_json(self.manifest, {"clips": [updated]})
        self.assertFalse(self.post()["cached"])

    def test_ensure_downloads_section_maps_exact_wav_and_caches(self):
        first = self.post(Origin=f"http://127.0.0.1:{self.port}")
        self.assertFalse(first["cached"])
        self.assertEqual(first["video_url"], MP4_URL)
        self.assertEqual(self.request("GET", first["video_url"])[2], MP4)
        self.assertTrue(self.post()["cached"])
        download, mux = (call.args[0] for call in self.run.call_args_list)
        self.assertIn("yt_dlp", download)
        self.assertNotIn("--cookies", download)
        section = download[download.index("--download-sections") + 1]
        self.assertRegex(section, r"^\*12\.50*-17(?:\.0+)?$")
        self.assertIn("https://www.bilibili.com/video/BV1test123", " ".join(download))
        inputs = [Path(mux[i + 1]) for i, v in enumerate(mux) if v == "-i"]
        self.assertEqual(inputs[1], self.wav)
        self.assertEqual([mux[i + 1] for i, v in enumerate(mux) if v == "-map"], ["0:v:0", "1:a:0"])
        data = preview.load_preview_catalog(self.config)
        product, = data["products"]
        group, = product["clips_by_variant"]
        self.assertEqual((data["total_cached_videos"], product["cached_video_count"],
                          group["cached_video_count"]), (1, 1, 1))
        self.assertTrue(group["clips"][0]["has_video"])
        self.assertEqual(list(self.mp4.parent.iterdir()), [self.mp4])

    def test_ensure_isolates_cookie_copy_and_removes_sidecars(self):
        cookie = self.config.cookie_file("bilibili")
        cookie.parent.mkdir()
        cookie.write_bytes(b"SESSION_FIXTURE")

        def mutate_copy(cmd, **options):
            if "yt_dlp" in cmd:
                copy = Path(options.get("cwd", ".")) / cmd[cmd.index("--cookies") + 1]
                self.assertNotEqual(copy, cookie)
                self.assertNotIn("SESSION_FIXTURE", str(cmd))
                self.assertEqual(copy.read_bytes(), cookie.read_bytes())
                copy.write_bytes(b"modified")
                copy.with_suffix(".part").touch()
            return fake_run(cmd, **options)

        self.run.side_effect = mutate_copy
        self.post()
        self.assertEqual(cookie.read_bytes(), b"SESSION_FIXTURE")
        self.assertEqual(list(self.mp4.parent.iterdir()), [self.mp4])
        self.assertEqual(list(cookie.parent.iterdir()), [cookie])

    def test_ensure_concurrent_requests_cut_once(self):
        barrier = Barrier(2, timeout=3)
        ensure = preview.ensure_video_clip

        def simultaneous(*args, **kwargs):
            barrier.wait()
            return ensure(*args, **kwargs)

        with patch.object(preview, "ensure_video_clip", side_effect=simultaneous), ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(self.post) for _ in range(2)]
            self.assertCountEqual([f.result()["cached"] for f in futures], [False, True])
        self.assertEqual(self.run.call_count, 2)
        self.assertEqual(self.mp4.read_bytes(), MP4)

    def test_command_errors_do_not_leak_or_leave_partial_output(self):
        detail = (r"C:\Users\PRIVATE_USER\hidden\cookies_bilibili.txt /private/fixture.mp4 "
                  "X-Header: PRIVATE_HEADER\nCookie: SESSDATA=PRIVATE_COOKIE\n"
                  "Authorization: Bearer PRIVATE_TOKEN\nhttps://example.invalid/?key=PRIVATE_KEY")
        for stage, timeout in (("yt-dlp", False), ("ffmpeg", False), ("yt-dlp", True)):
            with self.subTest(stage=stage, timeout=timeout):
                def fail(cmd, **options):
                    if stage == "ffmpeg" and "yt_dlp" in cmd:
                        return fake_run(cmd, **options)
                    output = command_target(cmd, options)
                    output.with_suffix(".part").write_bytes(b"partial")
                    if timeout:
                        raise subprocess.TimeoutExpired([detail], 1, stderr=detail)
                    return subprocess.CompletedProcess(cmd, 1, detail, detail)

                self.run.side_effect = fail
                logs = io.StringIO()
                with redirect_stderr(logs), redirect_stdout(logs):
                    result = self.post(CLIP, 500)
                self.assertIn(stage, result["error"].lower())
                for secret in ("PRIVATE_", "cookies_bilibili.txt", "/private/fixture.mp4", "X-Header"):
                    self.assertNotIn(secret, str(result) + logs.getvalue())
                self.assertFalse(self.mp4.exists())
                self.assertFalse(list(self.mp4.parent.glob("*")))

    def test_preview_csp_matches_inline_assets(self):
        status, headers, html = self.request("GET", "/")
        self.assertEqual(status, 200)
        policy = headers["Content-Security-Policy"]
        for directive in ("default-src 'none'", "frame-ancestors 'none'", "connect-src 'self'", "media-src 'self'"):
            self.assertIn(directive, policy)
        self.assertNotIn("unsafe-inline", policy)
        self.assertNotIn(b"innerHTML", html)
        for tag in ("script", "style"):
            content = html.split(f"<{tag}>".encode())[1].split(f"</{tag}>".encode())[0]
            digest = hashlib.sha256(content.replace(b"\r\n", b"\n")).digest()
            self.assertIn(f"{tag}-src 'sha256-{base64.b64encode(digest).decode()}'", policy)

    def test_catalog_quality_and_unique_hd_videos(self):
        self.mp4.parent.mkdir(parents=True)
        self.mp4.write_bytes(MP4)
        extra = [dict(CLIP, file=f"clip_{i:02}.wav") for i in (2, 3, 4)]
        for item in extra:
            self.wav.with_name(item["file"]).write_bytes(WAV)
        for name in ("clip_02.mp4", "clip_03.mp4"):
            self.mp4.with_name(name).write_bytes(MP4)
        write_json(self.products / "KM0002.json", {"clips_by_variant": [self.group, {"clips": extra}]})
        meta = self.mp4.with_name("video_clips_meta.json")
        for state in ("legacy", "corrupt"):
            with self.subTest(state=state):
                if state == "corrupt":
                    meta.write_bytes(b"{")
                catalog = preview.load_preview_catalog(self.config)
                self.assertEqual(catalog["total_hd_videos"], 0)
                clip = catalog["products"][0]["clips_by_variant"][0]["clips"][0]
                self.assertEqual(clip["video_quality"], "480p")

        write_json(meta, {"clips": {"clip_01.mp4": {"quality": "1080p"}, "clip_02.mp4": {"quality": "best"},
                                    "clip_03.mp4": {"quality": "bad"}, "clip_04.mp4": {"quality": "1080p"}}})
        catalog = json.loads(self.request("GET", "/api/catalog")[2])
        self.assertEqual((catalog["total_cached_videos"], catalog["total_hd_videos"]), (3, 2))
        first, second = catalog["products"]
        self.assertEqual((first["hd_video_count"], second["hd_video_count"]), (1, 2))
        groups = second["clips_by_variant"]
        self.assertEqual([g["hd_video_count"] for g in groups], [1, 1])
        self.assertEqual([c["video_quality"] for g in groups for c in g["clips"]],
                         ["1080p", "best", "480p", ""])

    def test_quality_handles_unreadable_meta_and_other_platforms(self):
        self.mp4.parent.mkdir(parents=True)
        self.mp4.write_bytes(MP4)
        for exc in (OSError, RuntimeError, ValueError):
            with self.subTest(exc=exc), patch.object(preview, "_video_meta_path", side_effect=exc):
                self.assertEqual(preview._enrich_clip(self.config, CLIP)["video_quality"], "480p")
        other = dict(CLIP, platform="douyin", source_id="123")
        for folder, filename, data in (("clips", "clip_01.wav", WAV), ("video_clips", "clip_01.mp4", MP4)):
            directory = self.config.derived_dir / folder / "douyin" / "123"
            directory.mkdir(parents=True)
            (directory / filename).write_bytes(data)
        self.assertEqual(preview._enrich_clip(self.config, other)["video_quality"], "")

    def test_ensure_explicit_quality_and_upgrade(self):
        meta = self.mp4.with_name("video_clips_meta.json")
        self.assertEqual(self.post(dict(CLIP, quality="480p"))["quality"], "480p")
        self.assertEqual(json.loads(meta.read_bytes())["clips"][self.mp4.name]["quality"], "480p")
        hd = dict(CLIP, quality="1080p")
        self.assertEqual(self.post(hd)["quality"], "480p")
        result = self.post(dict(hd, upgrade_quality=True))
        self.assertEqual((result["cached"], result["quality"]), (False, "1080p"))
        self.assertEqual(json.loads(meta.read_bytes())["clips"][self.mp4.name]["quality"], "1080p")
        self.assertEqual(self.run.call_count, 4)

    def test_ensure_respects_server_defaults_and_explicit_overrides(self):
        self.server.RequestHandlerClass = preview.make_handler(self.config, quality="1080p", upgrade_quality=True)
        cases = (
            ({}, ("1080p", True, True)),
            ({"upgrade_quality": False}, ("1080p", False, True)),
            ({"quality": "480p"}, ("480p", True, False)),
            ({"quality": "best", "upgrade_quality": False}, ("best", False, False)),
        )
        with patch.object(preview, "ensure_video_clip", wraps=preview.ensure_video_clip) as cut:
            for overrides, expected in cases:
                with self.subTest(overrides=overrides):
                    self.post(dict(CLIP, **overrides))
                    kwargs = cut.call_args.kwargs
                    actual = kwargs["quality"], kwargs["upgrade_quality"], kwargs["implicit_480p"]
                    self.assertEqual(actual, expected)

    def test_ensure_rejects_bad_optional_fields(self):
        for field, values in (("quality", ("4k", "", None, [], 1080)), ("upgrade_quality", (1, 0, "true", [], None))):
            for value in values:
                with self.subTest(field=field, value=value):
                    self.post({**CLIP, field: value}, 400)
        self.post(dict(CLIP, quality="1080p", upgrade_quality=True, extra=""), 400)
        self.post(b'{"quality":"best",' + json.dumps(dict(CLIP, quality="1080p"))[1:].encode(), 400)
        self.run.assert_not_called()

    def write_showcase(self, *clips, product_ids=(), directory=None):
        directory = directory or self.showcase
        write_json(directory / "showcase_clips.json", {
            "platform": "bilibili", "source_id": directory.name, "product_ids": product_ids,
            "quality": "1080p", "clips": clips or [{"file": SHOWCASE["file"]}],
        })
        (directory / SHOWCASE["file"]).write_bytes(MP4)

    def test_showcase_matches_product_or_source_and_deduplicates(self):
        # 第一款仅 sources 命中，第二款仅 product_ids 命中，第三款两处都命中。
        write_json(self.products / "KM0002.json", {"product_id": "KM0002"})
        source = {"platform": "bilibili", "source_id": CLIP["source_id"]}
        write_json(self.products / "KM0003.json", {"sources": [source]})
        write_json(self.products / "KM0004.json", {"product_id": "KM0004"})
        chapter = dict(file=SHOWCASE["file"], angle="appearance", source="chapter", label="配色与涂层",
                       keywords=["配色", "涂层"], start_sec=57.24, end_sec=69.24, duration_sec=12, quality="1080p")
        earlier = dict(file="showcase_02.mp4", start_sec=10, end_sec=22, angle="teardown", source="subtitle")
        self.write_showcase(chapter, earlier, chapter, product_ids=["KM0002", "KM0003"])
        (self.showcase / earlier["file"]).write_bytes(MP4)
        (self.showcase / chapter["file"]).write_bytes(b"x" * 2048)
        self.write_showcase(directory=self.showcase.with_name("BVother"), product_ids=["KM0002"])
        data = json.loads(self.request("GET", "/api/catalog")[2])
        self.assertEqual((data["products_with_showcase"], data["total_showcase_clips"]), (3, 3))
        self.assertEqual([p["showcase_count"] for p in data["products"]], [2, 3, 2, 0])
        for product in data["products"][:3]:
            first, second = product["showcase_clips"][:2]
            self.assertEqual((first["file"], first["angle"]), (earlier["file"], "teardown"))
            self.assertEqual({k: second[k] for k in chapter}, chapter)
            self.assertEqual((second["platform"], second["source_id"], second["size_kb"]),
                             ("bilibili", "BV1test123", 2))
            self.assertEqual(second["video_url"], SHOWCASE_URL)
            self.assertEqual(second["bili_url"], "https://www.bilibili.com/video/BV1test123?p=1&t=57")
            self.assertEqual((second["review_status"], second["review_note"]), ("", ""))
        selected = preview.load_preview_catalog(self.config, product_ids=["KM0001"])
        self.assertEqual((selected["products_with_showcase"], selected["total_showcase_clips"]), (1, 2))

    def test_showcase_skips_partial_manifests_and_unusable_files(self):
        self.assertEqual(preview.load_preview_catalog(self.config)["total_showcase_clips"], 0)
        fallback = dict(file=SHOWCASE["file"], quality="4k", angle="invalid", source="invalid",
                        keywords=[None, "", 1, *"ABCDEFG"])
        self.write_showcase(None, {"file": []}, {"file": "showcase_02.mp4"}, {"file": "showcase_03.mp4"},
                            {"file": "../showcase_01.mp4"}, fallback)
        (self.showcase / "showcase_02.mp4").touch()
        for name, content in (("BVbad", b'{"clips":'), ("BVempty", b"[]"), ("BVpartial", b'{"clips":1}')):
            directory = self.showcase.with_name(name)
            directory.mkdir()
            (directory / "showcase_clips.json").write_bytes(content)
        self.write_showcase(directory=self.showcase.with_name("notBV"), product_ids=["KM0001"])
        data = preview.load_preview_catalog(self.config)
        self.assertEqual(data["total_showcase_clips"], 1)
        item, = data["products"][0]["showcase_clips"]
        self.assertEqual((item["angle"], item["source"], item["quality"]), ("detail", "subtitle", "480p"))
        self.assertEqual(item["keywords"], list("ABCDEF"))
        self.run.assert_not_called()

    def test_showcase_get_head_and_ranges(self):
        self.write_showcase()
        size = len(MP4)
        for method in ("GET", "HEAD"):
            for spec, start, end in (("", 0, size - 1), ("2-7", 2, 7),
                                     ("10-", 10, size - 1), ("-4", size - 4, size - 1)):
                with self.subTest(method=method, spec=spec):
                    options = {"Range": "bytes=" + spec} if spec else {}
                    status, headers, body = self.request(method, SHOWCASE_URL, **options)
                    self.assertEqual(status, 206 if spec else 200)
                    self.assertEqual(headers["Content-Type"], "video/mp4")
                    self.assertEqual(headers["Accept-Ranges"], "bytes")
                    self.assertEqual(int(headers["Content-Length"]), end - start + 1)
                    if spec:
                        self.assertEqual(headers["Content-Range"], f"bytes {start}-{end}/{size}")
                    self.assertEqual(body, MP4[start:end + 1] if method == "GET" else b"")
            for invalid in (f"{size}-", "4-1", "-0", "0-1,4-5"):
                with self.subTest(method=method, invalid=invalid):
                    status, headers, body = self.request(method, SHOWCASE_URL, Range=f"bytes={invalid}")
                    self.assertEqual((status, headers["Content-Range"], body), (416, f"bytes */{size}", b""))

    def test_showcase_rejects_invalid_media_paths(self):
        self.write_showcase()
        for method in ("GET", "HEAD"):
            for bad in ("clip_01.mp4", "showcase_1.mp4", "showcase_00001.mp4", "showcase_%30%31.mp4",
                        "showcase_01.wav", "../showcase_01.mp4", "%2e%2e%5cshowcase_01.mp4"):
                with self.subTest(method=method, bad=bad):
                    self.assertEqual(self.request(method, SHOWCASE_URL.replace(SHOWCASE["file"], bad))[0], 400)
            for old, new in (("bilibili", "douyin"), ("BV1test123", "notBV"), ("BV1test123", "..")):
                self.assertEqual(self.request(method, SHOWCASE_URL.replace(old, new))[0], 400)
            self.assertEqual(self.request(method, SHOWCASE_URL.replace("_01.", "_0002."))[0], 404)
        self.run.assert_not_called()

    def test_showcase_rejects_linked_source_directory(self):
        outside = Path(self.enterContext(tempfile.TemporaryDirectory())) / SHOWCASE["source_id"]
        self.write_showcase(directory=outside, product_ids=["KM0001"])
        self.showcase.parent.mkdir(parents=True)
        link_directory(self.showcase, outside)
        self.assertEqual(preview.load_preview_catalog(self.config)["total_showcase_clips"], 0)
        for method in ("GET", "HEAD"):
            self.assertIn(self.request(method, SHOWCASE_URL)[0], (400, 404))

    def review(self, payload, expected=200, **headers):
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        headers.setdefault("Content-Type", "application/json; charset=utf-8")
        status, _, body = self.request("POST", REVIEW, raw, **headers)
        self.assertEqual(status, expected, body)
        result = json.loads(body)
        self.assertEqual(result["ok"], expected == 200)
        if expected == 200:
            payload = json.loads(raw)
            key = "{kind}:{platform}:{source_id}:{file}".format(**payload)
            self.assertEqual((result["key"], result["status"]), (key, payload["status"]))
            self.assertTrue(result["updated_at"])
        return result

    def test_review_create_update_and_clear_both_kinds_across_reloads(self):
        self.write_showcase(product_ids=["KM0002"])
        write_json(self.products / "KM0002.json", {"clips_by_variant": [self.group, self.group]})
        clip = preview.load_preview_catalog(self.config)["products"][0]["clips_by_variant"][0]["clips"][0]
        self.assertEqual((clip["review_status"], clip["review_note"]), ("", ""))
        with patch.object(preview, "atomic_json", wraps=atomic_json) as write:
            typing = self.review(dict(TYPING_REVIEW, note=" \t音\x00色\n清晰\x7f "),
                                 Origin=f"http://127.0.0.1:{self.port}")
            showcase = self.review(SHOWCASE_REVIEW)
            self.assertEqual(write.call_count, 2)
            self.assertEqual(write.call_args.args[0], self.ledger)
        self.assertEqual((typing["note"], showcase["note"]), ("音色清晰", ""))
        reviews = json.loads(self.ledger.read_bytes())["reviews"]
        self.assertEqual(set(reviews), {typing["key"], showcase["key"]})
        self.assertEqual(reviews[typing["key"]]["updated_at"], typing["updated_at"])
        self.assertFalse(self.ledger.with_name("preview_reviews.json.tmp").exists())
        catalog = preview.load_preview_catalog(IntakeConfig(root=self.config.root))
        counts = {"approved": 1, "flagged": 1, "rejected": 0}
        self.assertEqual(catalog["review_summary"], dict(counts, reviewed=2))
        for product in catalog["products"]:
            self.assertEqual(product["review_counts"], counts)
            for group in product["clips_by_variant"]:
                clip, = group["clips"]
                self.assertEqual((clip["review_status"], clip["review_note"]), ("approved", "音色清晰"))
            self.assertEqual(product["showcase_clips"][0]["review_status"], "flagged")

        self.review(dict(TYPING_REVIEW, status="rejected"))
        result = self.review(dict(SHOWCASE_REVIEW, status="", note="轴" * 201))
        self.assertEqual(result["note"], "轴" * 200)
        catalog = json.loads(self.request("GET", "/api/catalog")[2])
        self.assertEqual(catalog["review_summary"], {"reviewed": 1, "approved": 0, "flagged": 0, "rejected": 1})
        self.assertEqual(catalog["products"][0]["showcase_clips"][0]["review_note"], result["note"])
        for review in (SHOWCASE_REVIEW, TYPING_REVIEW):
            self.review(dict(review, status="", note=" \n"))
        self.assertEqual(json.loads(self.ledger.read_bytes())["reviews"], {})
        self.assertEqual(preview.load_preview_catalog(self.config)["review_summary"]["reviewed"], 0)
        self.run.assert_not_called()

    def test_review_validates_json_schema_and_loopback_headers_before_writing(self):
        raw = json.dumps(TYPING_REVIEW).encode()
        for invalid in (None, [], {}, b"\xff", b"{", raw.ljust(8193), b'{"status":"flagged",' + raw[1:],
                        dict(TYPING_REVIEW, kind="audio"), dict(TYPING_REVIEW, status="ok"),
                        dict(TYPING_REVIEW, file="clip_01.mp4"), dict(TYPING_REVIEW, platform="unknown"),
                        dict(TYPING_REVIEW, note=[]), dict(TYPING_REVIEW, extra=""),
                        dict(SHOWCASE_REVIEW, platform="douyin"), dict(SHOWCASE_REVIEW, source_id=".."),
                        dict(SHOWCASE_REVIEW, file="showcase_０１.mp4"),
                        dict(SHOWCASE_REVIEW, file="../showcase_01.mp4")):
            with self.subTest(invalid=str(invalid)[:140]):
                self.review(invalid, 400)
        for field in TYPING_REVIEW:
            with self.subTest(field=field):
                self.review({k: v for k, v in TYPING_REVIEW.items() if k != field}, 400)
                self.review({**TYPING_REVIEW, field: None}, 400)
        self.review(raw, 400, **{"Content-Type": "text/plain"})
        self.assertEqual(self.request("POST", REVIEW, raw)[0], 400)
        for headers in ({"Host": "foreign.example"}, {"Origin": "https://foreign.example"}, {"Origin": "null"}):
            self.review(raw, 403, **headers)
        self.assertFalse(self.ledger.exists())
        self.review(raw.ljust(8192))

    def test_review_concurrent_writes_preserve_both_records(self):
        self.write_showcase()
        barrier = Barrier(2, timeout=3)

        def submit(payload):
            barrier.wait()
            return self.review(payload)["key"]

        with ThreadPoolExecutor(2) as pool:
            keys = set(pool.map(submit, (TYPING_REVIEW, SHOWCASE_REVIEW)))
        self.assertEqual(set(json.loads(self.ledger.read_bytes())["reviews"]), keys)
        self.assertEqual(preview.load_preview_catalog(self.config)["review_summary"]["reviewed"], 2)

    def test_review_export_sanitizes_entries_and_uses_attachment_headers(self):
        self.assertEqual(json.loads(self.request("GET", EXPORT)[2])["reviews"], {})
        self.assertFalse(self.ledger.exists())
        key = self.review(TYPING_REVIEW)["key"]
        data = json.loads(self.ledger.read_bytes())
        entry = data["reviews"][key]
        entry.update(note="\x00 复听\n ", extra="PRIVATE")
        data["reviews"].update({"bad": entry, "typing:bilibili:../:clip_02.wav": entry,
                                "typing:bilibili:BVother:clip_03.wav": dict(entry, status="invalid")})
        write_json(self.ledger, data)
        status, headers, body = self.request("GET", EXPORT)
        self.assertEqual(status, 200)
        self.assertEqual(headers.get_content_type(), "application/json")
        self.assertEqual(headers["Content-Disposition"], 'attachment; filename="keymind_preview_reviews.json"')
        exported = json.loads(body)
        self.assertEqual(exported["version"], 1)
        self.assertTrue(exported["exported_at"])
        self.assertEqual(exported["reviews"], {key: {"status": "approved", "note": "复听",
                                                    "updated_at": entry["updated_at"]}})
        self.assertEqual(self.request("GET", EXPORT, Host="foreign.example")[0], 403)

    def test_review_failed_replace_or_corrupt_ledger_does_not_overwrite_data(self):
        self.review(TYPING_REVIEW)
        original = self.ledger.read_bytes()
        with patch.object(os, "replace", side_effect=OSError("PRIVATE")):
            result = self.review(dict(TYPING_REVIEW, status="rejected"), 500)
            self.assertNotIn("PRIVATE", str(result))
        self.assertEqual(self.ledger.read_bytes(), original)
        self.ledger.write_bytes(b'{"version":1,"reviews":')
        catalog = preview.load_preview_catalog(self.config)
        self.assertEqual(catalog["total_clips"], 1)
        self.assertTrue(catalog["review_error"])
        self.assertEqual(self.request("GET", EXPORT)[0], 500)
        self.review(TYPING_REVIEW, 500)
        self.assertEqual(self.ledger.read_bytes(), b'{"version":1,"reviews":')

    def test_review_rejects_linked_index_directory(self):
        outside = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write_json(outside / "derived_summary.json", {"cost_cny": 999})
        link_directory(self.ledger.parent, outside)
        catalog = preview.load_preview_catalog(self.config)
        self.assertIsNone(catalog["cost_cny"])
        self.assertTrue(catalog["review_error"])
        status, _, _ = self.request("POST", REVIEW, json.dumps(TYPING_REVIEW), **{"Content-Type": "application/json"})
        self.assertIn(status, (400, 500))
        self.assertEqual(list(outside.iterdir()), [outside / "derived_summary.json"])


class PrecutTests(unittest.TestCase):
    def setUp(self):
        self.config = IntakeConfig(root=Path(self.enterContext(tempfile.TemporaryDirectory())))
        self.products = self.config.derived_dir / "products"
        self.audio = self.config.clips_dir("bilibili", CLIP["source_id"])
        self.video = self.config.derived_dir / "video_clips" / "bilibili" / CLIP["source_id"]
        self.out = io.StringIO()
        self.sleeps = []
        self.enterContext(patch.object(preview, "resolve_ffmpeg", return_value="ffmpeg"))
        self.run = self.enterContext(patch.object(subprocess, "run", side_effect=fake_run))
        self.enterContext(patch.object(subprocess, "Popen", side_effect=AssertionError("禁止外部命令")))

    def clips(self, count, source=CLIP["source_id"], platform="bilibili"):
        directory = self.config.clips_dir(platform, source)
        clips = [dict(platform=platform, source_id=source, file=f"clip_{n:02}.wav",
                      start_sec=n * 5, end_sec=n * 5 + 4, sha256=hashlib.sha256(WAV).hexdigest())
                 for n in range(1, count + 1)]
        write_json(directory / "clips.json", {"clips": clips})
        for clip in clips:
            wav = directory / clip["file"]
            wav.write_bytes(WAV)
            os.utime(wav, (100, 100))
        return clips

    def product(self, number, *groups):
        write_json(self.products / f"KM{number:04}.json", {"clips_by_variant": [
            {"variant_label": f"版本{i}", "clips": clips} for i, clips in enumerate(groups, 1)]})

    def precut(self, **kwargs):
        kwargs.setdefault("sleep", self.sleeps.append)
        return preview.precut_video_clips(self.config, out=self.out, **kwargs)

    def test_quality_presets_and_atomic_source_metadata(self):
        self.clips(3)
        path = self.video / "video_clips_meta.json"
        presets = (
            ("480p", "bv[height<=480]/bv[width<=480]/b[height<=480]/wv", "24"),
            ("1080p", "bv[height<=1080]/bv[width<=1920]/b[height<=1080]/bv/b", "18"),
            ("best", "bv/b", "18"),
        )
        with patch.object(preview, "atomic_json", wraps=atomic_json) as write:
            for n, (quality, fmt, crf) in enumerate(presets, 1):
                with self.subTest(quality=quality):
                    self.run.reset_mock()
                    name = f"clip_{n:02}.wav"
                    result = preview.ensure_video_clip(self.config, "bilibili", CLIP["source_id"],
                                                       name, quality=quality)
                    self.assertEqual((result["cached"], result["quality"]), (False, quality))
                    download, mux = [call.args[0] for call in self.run.call_args_list]
                    self.assertEqual(download[download.index("-f") + 1], fmt)
                    self.assertEqual(mux[mux.index("-crf") + 1], crf)
                    self.assertEqual(write.call_args.args[0], path)
                    entries = json.loads(path.read_text(encoding="utf-8"))["clips"]
                    self.assertEqual(len(entries), n)
                    entry = entries[f"clip_{n:02}.mp4"]
                    self.assertEqual((entry["quality"], entry["crf"], entry["size_bytes"]),
                                     (quality, int(crf), len(MP4)))
                    self.assertEqual(entry["wav_mtime_ns"], (self.audio / name).stat().st_mtime_ns)
                    self.assertTrue(entry["updated_at"])

    def test_upgrade_legacy_cache_only_on_request_and_never_downgrade(self):
        self.product(1, self.clips(1))
        self.video.mkdir(parents=True)
        cached = self.video / "clip_01.mp4"
        cached.write_bytes(b"legacy")
        args = (self.config, "bilibili", CLIP["source_id"], CLIP["file"])
        self.assertEqual(preview.ensure_video_clip(*args, quality="1080p")["quality"], "480p")
        self.assertEqual(self.precut(quality="1080p")["already_cached"], 1)
        self.run.assert_not_called()
        opts = dict(quality="1080p", upgrade_quality=True)
        self.assertTrue(preview.collect_precut_targets(self.config, **opts)[0]["needs_cut"])
        self.assertTrue(preview.load_preview_catalog(self.config)["products"][0]
                        ["clips_by_variant"][0]["clips"][0]["has_video"])
        result = self.precut(**opts)
        self.assertEqual((result["already_cached"], result["newly_cut"]), (0, 1))
        self.assertEqual(cached.read_bytes(), MP4)
        self.run.reset_mock()
        self.assertEqual(self.precut(**opts)["already_cached"], 1)
        for quality in ("480p", "1080p"):
            result = preview.ensure_video_clip(*args, quality=quality, upgrade_quality=True)
            self.assertEqual((result["cached"], result["quality"]), (True, "1080p"))
        self.run.assert_not_called()

    def test_failed_upgrade_keeps_previous_video_and_quality(self):
        self.product(1, self.clips(1))
        self.precut()
        meta = self.video / "video_clips_meta.json"
        before = meta.read_bytes()
        self.run.side_effect = OSError("下载失败")
        self.assertEqual(self.precut(quality="1080p", upgrade_quality=True)["failed"], 1)
        self.assertEqual((self.video / "clip_01.mp4").read_bytes(), MP4)
        self.assertEqual(meta.read_bytes(), before)

    def test_simultaneous_clips_for_one_source_share_metadata(self):
        self.clips(2)
        barrier = Barrier(2, timeout=3)

        def simultaneous(cmd, **options):
            if "yt_dlp" in cmd:
                barrier.wait()
            return fake_run(cmd, **options)

        with ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(preview.ensure_video_clip, self.config, "bilibili", CLIP["source_id"],
                                   f"clip_{n:02}.wav", quality="1080p", runner=simultaneous)
                       for n in (1, 2)]
            self.assertTrue(all(f.result()["ok"] for f in futures))
        entries = json.loads((self.video / "video_clips_meta.json").read_bytes())["clips"]
        self.assertEqual(set(entries), {"clip_01.mp4", "clip_02.mp4"})

    def test_concurrent_upgrade_waits_for_legacy_cut_then_upgrades_once(self):
        self.clips(1)
        started, waiting = Event(), Event()
        downloads = []

        class PendingCut(preview.Future):
            def result(self, timeout=None):
                waiting.set()
                return super().result(timeout=3)

        def run(cmd, **options):
            if "yt_dlp" in cmd:
                downloads.append(cmd[cmd.index("-f") + 1])
                if len(downloads) == 1:
                    started.set()
                    self.assertTrue(waiting.wait(3))
            return fake_run(cmd, **options)

        args = (self.config, "bilibili", CLIP["source_id"], CLIP["file"])
        with patch.object(preview, "Future", PendingCut), ThreadPoolExecutor(2) as pool:
            original = pool.submit(preview.ensure_video_clip, *args, runner=run)
            self.assertTrue(started.wait(3))
            upgrade = pool.submit(preview.ensure_video_clip, *args, runner=run, quality="1080p", upgrade_quality=True)
            self.assertEqual(original.result()["quality"], "480p")
            self.assertEqual(upgrade.result()["quality"], "1080p")
        self.assertEqual(len(downloads), 2)
        self.assertIn("height<=480", downloads[0])
        self.assertIn("height<=1080", downloads[1])

    def test_product_filter_applies_before_deduplication_and_precut(self):
        a, b = self.clips(2)
        self.product(1, [a, b])
        self.product(2, [b])
        for ids in (["KM0002"], {"KM0002"}, ("KM0002",)):
            target, = preview.collect_precut_targets(self.config, product_ids=ids)
            self.assertEqual((target["product_id"], target["file"]), ("KM0002", b["file"]))
        self.assertEqual(self.precut(product_ids=[])["total_targets"], 0)
        self.assertEqual(self.precut(product_ids=["KM0002"])["newly_cut"], 1)
        self.assertFalse((self.video / "clip_01.mp4").exists())
        self.assertTrue((self.video / "clip_02.mp4").is_file())

    def test_invalid_quality_rejected_before_cut_or_scan(self):
        with self.assertRaises(ValueError):
            preview.ensure_video_clip(self.config, "bilibili", CLIP["source_id"], CLIP["file"], quality="hd")
        with self.assertRaises(ValueError):
            preview.collect_precut_targets(self.config, quality="hd")
        with self.assertRaises(ValueError):
            self.precut(quality="hd")
        self.run.assert_not_called()

    def test_cli_routes_shared_precut_options_and_showcase_only(self):
        root = ["--root", str(self.config.root)]
        options = ["--precut", "--quality", "1080p", "--upgrade-quality", "--delay", "1",
                   "--cooldown", "20", "--limit", "2", "--product-ids", "KM0001", "KM0002"]
        summary = dict(total_targets=3, already_cached=1, newly_cut=2, failed=0, stopped_reason="limit")
        with patch.object(preview, "precut_video_clips", return_value=summary) as typing, \
                patch("pipelines.video_intake.showcase.precut_showcase_clips",
                      return_value=dict(summary, total_assets=1, no_window=0)) as showcase, \
                redirect_stdout(self.out):
            self.assertEqual(preview.main(root + options + ["--showcase"]), 0)
            for cut in (typing, showcase):
                self.assertEqual(cut.call_args.args[0].root, self.config.root)
                for name, value in dict(quality="1080p", upgrade_quality=True, delay_sec=1, cooldown_sec=20,
                                        limit=2, product_ids=["KM0001", "KM0002"]).items():
                    self.assertEqual(cut.call_args.kwargs[name], value)
            self.assertIn("评测", self.out.getvalue())
            self.assertEqual(preview.main(root + options + ["--showcase-only"]), 0)
            self.assertEqual((typing.call_count, showcase.call_count), (1, 2))
        self.run.assert_not_called()

    def test_cli_rejects_invalid_combinations_before_serving(self):
        with patch.object(preview, "serve") as serve, redirect_stderr(self.out):
            for flags in (["--showcase"], ["--showcase-only"], ["--product-ids", "KM0001"],
                          ["--precut", "--quality", "hd"]):
                with self.subTest(flags=flags), self.assertRaises(SystemExit):
                    preview.main(["--root", str(self.config.root)] + flags)
            serve.assert_not_called()

    def test_cli_interrupt_and_breaker_also_stop_showcase_downloads(self):
        with patch.object(preview, "precut_video_clips") as typing, \
                patch("pipelines.video_intake.showcase.precut_showcase_clips") as showcase, \
                redirect_stdout(self.out):
            for reason in ("interrupted", "circuit_breaker"):
                typing.return_value = dict(total_targets=1, already_cached=0, newly_cut=0, failed=1,
                                           stopped_reason=reason)
                preview.main(["--root", str(self.config.root), "--precut", "--showcase"])
                showcase.assert_not_called()

    def test_collect_prioritizes_globally_before_deduplicating(self):
        a, b, c, d, e, f = self.clips(6)
        g, = self.clips(1, "BVother")
        other = self.clips(1, "123", "douyin")
        self.product(1, other, [*other, a, b, c], [d, e])
        self.product(2, [c, e], [g, a])
        self.product(3, [a, f], [d, b])
        self.product(4, other)
        self.video.mkdir(parents=True)
        (self.video / "clip_04.mp4").write_bytes(MP4)

        def target(clip, product, variant, tier):
            return dict(platform="bilibili", source_id=clip["source_id"], file=clip["file"],
                        has_video=clip == d, product_id=product, variant_label=variant, tier=tier)

        expected = [target(a, "KM0001", "版本2", "per_product"),
                    target(c, "KM0002", "版本1", "per_product"),
                    target(d, "KM0001", "版本3", "per_variant"),
                    target(g, "KM0002", "版本2", "per_variant"),
                    target(b, "KM0001", "版本2", "all"),
                    target(e, "KM0001", "版本3", "all"),
                    target(f, "KM0003", "版本1", "all")]
        for scope, count in (("per_product", 2), ("per_variant", 4), ("all", 7)):
            with self.subTest(scope=scope):
                self.assertEqual(preview.collect_precut_targets(self.config, scope=scope), expected[:count])
        self.assertEqual(preview.collect_precut_targets(self.config), expected)
        with self.assertRaises(ValueError):
            preview.collect_precut_targets(self.config, scope="typo")

    def test_limit_then_resume_preserves_wavs_and_skips_cached_downloads(self):
        self.product(1, self.clips(6))
        self.video.mkdir(parents=True)
        for n in (1, 3, 6):
            (self.video / f"clip_{n:02}.mp4").write_bytes(MP4)

        def originals():
            return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.audio.glob("*.wav")}

        before = originals()
        result = self.precut(limit=2, delay_sec=2.5, follow_sec=60, max_idle_rounds=2)
        self.assertEqual(result, dict(total_targets=6, already_cached=3, newly_cut=2, failed=0,
                                      stopped_reason="limit"))
        self.assertEqual(self.run.call_count, 4)
        self.assertEqual(self.sleeps, [2.5])
        self.assertFalse((self.video / "clip_05.mp4").exists())
        self.assertRegex(self.out.getvalue(), r"\[\d+/6\].*KM0001.*BV1test123.*clip_02.wav.*KB")
        self.assertEqual(self.precut(), dict(total_targets=6, already_cached=5, newly_cut=1,
                                             failed=0, stopped_reason="completed"))
        self.run.reset_mock()
        self.assertEqual(self.precut()["already_cached"], 6)
        self.run.assert_not_called()
        self.assertEqual(self.sleeps, [2.5])
        self.assertEqual(originals(), before)

    def test_delay_only_between_downloads_even_if_cache_or_manifest_changes(self):
        clips = self.clips(4)
        self.product(1, clips)
        events = []

        def run(cmd, **options):
            if "yt_dlp" in cmd:
                events.append("下载")
                # 扫描后另一个进程已生成第二段，第四段还在等新清单。
                (self.video / "clip_02.mp4").write_bytes(MP4)
                write_json(self.audio / "clips.json", {"clips": clips[:3]})
            return fake_run(cmd, **options)

        result = self.precut(runner=run, ffmpeg_bin="ffmpeg", sleep=events.append)
        self.assertEqual(events, ["下载", 3.5, "下载"])
        self.assertEqual(result, dict(total_targets=4, already_cached=1, newly_cut=2, failed=1,
                                      stopped_reason="completed"))
        self.run.assert_not_called()

    def test_cooldown_recovers_and_success_resets_the_streak(self):
        self.product(1, self.clips(6))
        downloads = []

        def run(cmd, **options):
            if "yt_dlp" in cmd:
                downloads.append(cmd[cmd.index("--download-sections") + 1])
                if len(downloads) not in (3, 6):
                    raise OSError("PRIVATE_COOKIE")
            return fake_run(cmd, **options)

        result = self.precut(runner=run, delay_sec=0, cooldown_sec=7, max_consecutive_failures=2)
        self.assertEqual(result, dict(total_targets=6, already_cached=0, newly_cut=2, failed=4,
                                      stopped_reason="completed"))
        self.assertEqual(len(set(downloads)), 6)
        self.assertEqual(self.sleeps, [7, 7])
        self.assertIn("冷却", self.out.getvalue())
        self.assertNotIn("PRIVATE_COOKIE", self.out.getvalue())

    def test_circuit_breaker_stops_after_one_cooldown_or_immediately_if_disabled(self):
        self.product(1, self.clips(6))
        secret = r"C:\private\cookies.txt SESSDATA=PRIVATE"
        for cooldown, attempts in ((300, 4), (0, 3)):
            with self.subTest(cooldown=cooldown):
                self.sleeps.clear()
                with patch.object(preview, "ensure_video_clip", side_effect=OSError(secret)) as cut:
                    result = self.precut(delay_sec=0, cooldown_sec=cooldown, follow_sec=1)
                self.assertEqual(result["stopped_reason"], "circuit_breaker")
                self.assertEqual(result["failed"], attempts)
                self.assertEqual(cut.call_count, attempts)
                self.assertEqual(self.sleeps, [cooldown] if cooldown else [])
                self.assertNotIn("PRIVATE", self.out.getvalue())
                self.assertNotIn("cookies.txt", self.out.getvalue())
                self.assertIn("失败", self.out.getvalue())

    def test_last_clip_gets_one_retry_unless_limit_is_exhausted(self):
        self.product(1, self.clips(1))
        self.run.side_effect = OSError("下载失败")
        result = self.precut(max_consecutive_failures=1, limit=1)
        self.assertEqual((result["stopped_reason"], result["failed"]), ("limit", 1))
        self.assertEqual(self.sleeps, [])
        result = self.precut(max_consecutive_failures=1)
        self.assertEqual((result["stopped_reason"], result["failed"]), ("circuit_breaker", 2))
        self.assertEqual(self.sleeps, [300])
        self.assertEqual(self.run.call_count, 3)

    def test_follow_rescans_until_consecutive_empty_polls(self):
        self.product(1, self.clips(1))

        def follow(seconds):
            self.sleeps.append(seconds)
            if len(self.sleeps) == 1:
                (self.products / "KM0002.json").write_bytes(b'{"unfinished":')
            elif len(self.sleeps) == 2:
                self.product(2, self.clips(1, "BVnew"))
            elif len(self.sleeps) > 4:
                self.fail("未按空闲轮数退出")

        result = self.precut(follow_sec=10, max_idle_rounds=2, sleep=follow)
        self.assertEqual(result, dict(total_targets=2, already_cached=0, newly_cut=2, failed=0,
                                      stopped_reason="completed"))
        self.assertEqual(self.sleeps, [10] * 4)
        self.assertEqual(self.run.call_count, 4)
        self.assertIn("KM0002", self.out.getvalue())

    def test_follow_rechecks_cache_freshness_for_the_same_clip(self):
        self.product(1, self.clips(1))
        self.video.mkdir(parents=True)
        mp4 = self.video / "clip_01.mp4"
        mp4.write_bytes(MP4)

        def follow(seconds):
            self.sleeps.append(seconds)
            if len(self.sleeps) == 1:
                os.utime(mp4, (50, 50))  # 模拟同名 WAV 已比 MP4 更新
            elif len(self.sleeps) > 2:
                self.fail("已更新的片段被重复预切")

        result = self.precut(follow_sec=5, max_idle_rounds=1, sleep=follow)
        self.assertEqual(result, dict(total_targets=1, already_cached=1, newly_cut=1, failed=0,
                                      stopped_reason="completed"))
        self.assertEqual(self.sleeps, [5, 5])
        self.assertEqual(self.run.call_count, 2)

    def test_interrupt_during_download_keeps_completed_work_resumable(self):
        self.product(1, self.clips(2))

        def run(cmd, **options):
            if "yt_dlp" in cmd and (self.video / "clip_01.mp4").exists():
                raise KeyboardInterrupt
            return fake_run(cmd, **options)

        result = self.precut(runner=run, delay_sec=0)
        self.assertEqual(result, dict(total_targets=2, already_cached=0, newly_cut=1, failed=0,
                                      stopped_reason="interrupted"))
        self.assertEqual(self.precut()["newly_cut"], 1)

    def test_cli_precut_runs_without_http_and_follows_with_bounded_polls(self):
        self.product(1, self.clips(2))
        root = ["--root", str(self.config.root)]
        with patch.object(preview, "serve") as serve, redirect_stdout(self.out), patch("time.sleep") as sleep:
            self.assertEqual(preview.main(root + ["--precut", "--scope", "per_product", "--delay", "0",
                                                  "--cooldown", "0", "--follow", "5", "--idle-rounds", "2"]), 0)
            serve.assert_not_called()
            self.assertEqual([call.args for call in sleep.call_args_list], [(5.0,), (5.0,)])
            self.assertEqual(self.run.call_count, 2)
            self.assertIn("预切", self.out.getvalue())
            self.assertIn("KM0001", self.out.getvalue())
            sleep.reset_mock()
            self.assertEqual(preview.main(root + ["--precut", "--follow", "1", "--limit", "1"]), 0)
            self.assertIn("达到上限", self.out.getvalue())
            sleep.assert_not_called()
            self.assertEqual(preview.main(root + ["--precut", "--follow", "1"]), 0)
            self.assertEqual(sleep.call_count, 12)
            self.assertEqual(self.run.call_count, 4)
            self.assertEqual(preview.main(root), 0)
            serve.assert_called_once_with(self.config.root, "127.0.0.1", 8765)

    def test_cli_rejects_invalid_precut_flags_before_processing(self):
        for flag, value in (("--scope", "other"), ("--delay", "-1"), ("--delay", "nan"),
                            ("--cooldown", "inf"), ("--cooldown", "-2"), ("--limit", "0"),
                            ("--limit", "-1"), ("--limit", "1.5"), ("--follow", "-1"),
                            ("--follow", "bad"), ("--idle-rounds", "-1"), ("--idle-rounds", "0")):
            err = io.StringIO()
            with self.subTest(flag=flag, value=value), redirect_stderr(err):
                with self.assertRaises(SystemExit) as error:
                    preview.main(["--root", str(self.config.root), "--precut", flag, value])
                self.assertNotEqual(error.exception.code, 0)
                self.assertIn(flag, err.getvalue().splitlines()[-1])
                self.assertNotIn("unrecognized arguments", err.getvalue())
        self.run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
