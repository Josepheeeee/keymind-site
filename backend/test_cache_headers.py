"""缓存策略与真实 HTTP 响应，所有静态文件和媒体均在临时目录生成。"""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi.testclient import TestClient

from backend.presentation.api import create
from backend.presentation.cache_headers import cache_control_for

IMMUTABLE = "public, max-age=31536000, immutable"
DAY = "public, max-age=86400"
NO_STORE = "no-store"
MODEL = "/models/keyboard3d/cases/ansi-80.glb"
TEXTURE = "/models/keyboard3d/textures/wood-grain.webp"
IMAGE = "a" * 64 + ".webp"
AUDIO = "b" * 64 + ".wav"
PHOTO = f"/api/v1/media/v3/photos/{IMAGE}"
STUDIO = f"/api/v1/media/v3/studio/{IMAGE}"
PACKED = f"/api/v1/media/v3/audio/{AUDIO}"
CLIP = "/api/v1/media/v3/clips/clip1"
LEGACY = f"/api/v1/media/r001/{AUDIO}"
STATIC = ("/assets/index-Ab12.js", "/assets/main-Cd34.css")


class CachePolicyTests(unittest.TestCase):
    def test_status_precedes_path_and_query(self):
        for path in (*STATIC, PHOTO, STUDIO, PACKED, CLIP, LEGACY, MODEL, TEXTURE, "/"):
            for status in (400, 403, 404, 416, 429, 500, 503):
                with self.subTest(path=path, status=status):
                    self.assertEqual(cache_control_for(path, status, "v=2"), NO_STORE)

    def test_success_partial_and_revalidation(self):
        for status in (200, 206, 304):
            for path in (*STATIC, PHOTO, STUDIO, PACKED):
                self.assertEqual(cache_control_for(path, status), IMMUTABLE)
            for path in (CLIP, LEGACY):
                self.assertEqual(cache_control_for(path, status, "v=2"), DAY)
            for path in (MODEL, TEXTURE):
                self.assertEqual(cache_control_for(path, status), DAY)
                self.assertEqual(cache_control_for(path, status, "v="), DAY)
                self.assertEqual(cache_control_for(path, status, "v=2"), IMMUTABLE)
                self.assertEqual(cache_control_for(path, status, "20261228"), IMMUTABLE)

    def test_only_known_static_namespaces_opt_in(self):
        for path in (
            "/", "/index.html", "/other.js", "/assets-old/index.js",
            "/models/keyboard3d-old/x.glb", "/api/v1/features",
            "/api/v1/catalog/browse", "/api/v1/knowledge/lookup",
            "/api/v1/voice/ticket", "/api/v1/ag-ui/run", "/api/v1/media/",
            "/api/v1/media/v3/photos-other/x", "/api/v1/media/v3/private/x",
        ):
            with self.subTest(path=path):
                self.assertEqual(cache_control_for(path, 200, "v=2"), NO_STORE)


class CacheResponseTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        dist = root / "dist"
        media = root / "media"
        for url in ("/index.html", *STATIC, MODEL, TEXTURE):
            file = dist / url.lstrip("/")
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(b"test")
        for url in (PHOTO, STUDIO, PACKED):
            file = media / url.removeprefix("/api/v1/media/v3/")
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(b"test")
        (media / AUDIO).write_bytes(b"test")

        version = SimpleNamespace(photo=None, recording=LEGACY, curve=None, simulated=False)
        self.catalog = SimpleNamespace(
            revision="r001", by_id={"K01": version}, clip_paths={"clip1": media / AUDIO},
            browse=lambda *args: {"items": []},
        )
        app = create(self.catalog, None, None, None, None, dist, media_folder=root, media_v3_dir=media)
        self.client = self.enterContext(TestClient(app, raise_server_exceptions=False))

    def check_header(self, response, status, policy):
        self.assertEqual(response.status_code, status, response.url)
        self.assertEqual(response.headers.get("cache-control"), policy, response.url)

    def test_successful_get_head_and_range(self):
        for path in (*STATIC, PHOTO, STUDIO, PACKED, MODEL + "?v=2", TEXTURE + "?v=2"):
            self.check_header(self.client.get(path), 200, IMMUTABLE)
        for path in (MODEL, TEXTURE, CLIP, LEGACY):
            self.check_header(self.client.head(path), 200, DAY)
        etag = self.client.head(STATIC[0]).headers["etag"]
        self.check_header(self.client.get(STATIC[0], headers={"If-None-Match": etag}), 304, IMMUTABLE)
        for path, policy in ((PACKED, IMMUTABLE), (CLIP, DAY), (LEGACY, DAY)):
            response = self.client.get(path, headers={"Range": "bytes=0-1"})
            self.check_header(response, 206, policy)
            self.assertEqual(response.content, b"te")
            self.assertEqual(response.headers["x-content-type-options"], "nosniff")

    def test_html_and_dynamic_endpoints(self):
        for path in ("/", "/index.html?v=2", "/api/v1/features", "/api/v1/knowledge/lookup?term=abc"):
            self.check_header(self.client.get(path), 200, NO_STORE)
        data = {"requestId": "1", "category": "keyboard"}
        self.check_header(self.client.post("/api/v1/catalog/browse", json=data), 200, NO_STORE)
        self.check_header(self.client.post("/api/v1/voice/ticket", json={"requestId": "1"}), 503, NO_STORE)

    def test_missing_files_and_rejected_requests(self):
        for path in ("/assets/missing.js", MODEL + ".missing?v=2", PHOTO + ".invalid", CLIP + "2"):
            self.check_header(self.client.get(path), 404, NO_STORE)
        self.check_header(self.client.get(PACKED, headers={"Range": "bytes=99-"}), 416, NO_STORE)
        self.check_header(self.client.post("/api/v1/catalog/browse"), 403, NO_STORE)
        self.check_header(self.client.post("/api/v1/local/media-review/hidden"), 404, NO_STORE)

    def test_unhandled_error_uses_default_body_without_cache(self):
        self.catalog.browse = Mock(side_effect=RuntimeError("private detail"))
        data = {"requestId": "1", "category": "keyboard"}
        response = self.client.post("/api/v1/catalog/browse", json=data)
        self.check_header(response, 500, NO_STORE)
        self.assertEqual(response.text, "Internal Server Error")


class GzipConfigTests(unittest.TestCase):
    def test_tls_server_compresses_static_types(self):
        path = Path(__file__).resolve().parents[1] / "deploy/nginx/keymind.conf"
        server = path.read_text(encoding="utf-8").split("listen 443", 1)[1].split("location", 1)[0]
        for directive in ("gzip on;", "gzip_comp_level 5;", "gzip_min_length 1024;", "gzip_vary on;"):
            self.assertIn(directive, server)
        types = server.split("gzip_types", 1)[1].split(";", 1)[0].split()
        self.assertTrue({
            "text/plain", "text/css", "text/javascript", "application/javascript", "application/json",
            "model/gltf-binary", "application/octet-stream", "image/svg+xml",
        }.issubset(types))
