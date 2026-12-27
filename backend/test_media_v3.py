"""照片采集、外观配置和挑图台的离线回归。所有图片和台账均在测试内生成。"""

import base64
import csv
import hashlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from PIL import Image, ImageColor, ImageDraw

from backend.experimental_v3 import media_manifest as manifest
from backend.experimental_v3 import media_pipeline as pipeline
from backend.experimental_v3.ingest import ingest_product
from backend.experimental_v3.media_appearance import (
    compose_real_topdown_studio, is_clean_white_topdown, make_appearance,
)
from backend.experimental_v3.normalize import Normalizer
from backend.experimental_v3.schema import KEYBOARD_SCHEMA, create_schema, register_schema
from backend.presentation.api import create
from backend.test_catalog_v3 import block, product, spec


API = "/api/v1/local/media-review"
PAGE = "/local/media-review"
LOCAL = "http://127.0.0.1:8788"
MODEL = "KM0001"
DEFAULT = manifest.entry_key(MODEL)
PINK = manifest.entry_key(MODEL, "粉色")
BLUE = manifest.entry_key(MODEL, "蓝色")
COLORS = ("case_color", "alpha_color", "mod_color", "accent_color", "legend_color", "studio_bg")


def keyboard(alpha="#6c97d4"):
    photo = Image.new("RGB", (800, 400), "white")
    draw = ImageDraw.Draw(photo)
    draw.rectangle((40, 50, 760, 350), "#343545")
    for row in range(5):
        for col in range(14):
            x, y = 52 + 50 * col, 66 + 54 * row
            color = "#527c63" if col in (0, 13) or row == 4 else alpha
            if (row, col) in ((0, 0), (2, 13), (4, 6)):
                color = "#ed6a2a"
            draw.rectangle((x, y, x + 44, y + 49), color)
    return photo


def dark_keyboard(switch=False):
    photo = Image.new("RGB", (800, 800), "white")
    draw = ImageDraw.Draw(photo)
    draw.rectangle((40, 150, 759, 449), "#141516")
    draw.rectangle((56, 166, 743, 433), "#303133")
    if switch:
        draw.rectangle((632, 620, 741, 729), "#86e34e")
    return photo


def encoded(image, fmt="PNG"):
    buf = io.BytesIO()
    image.save(buf, fmt)
    return buf.getvalue()


def luminance(color):
    # 独立计算相对亮度，防止只校验字色字符串合法却看不清图例。
    channels = [x / 255 for x in ImageColor.getrgb(color)]
    linear = [x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4 for x in channels]
    return sum(x * weight for x, weight in zip(linear, (.2126, .7152, .0722)))


class MediaCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.media = self.root / "media"
        self.db = self.root / "catalog_v3.db"
        self.csv = self.root / "sources.csv"

    def init(self):
        shared = {k: [spec(k, v)] for k, v in (
            ("配列", "87%"), ("旋钮", "有"), ("屏幕", "有"), ("外壳材质", "铝合金"), ("键帽高度", "OEM")
        )}
        with closing(sqlite3.connect(self.db)) as db:
            create_schema(db)
            register_schema(db, "keyboard", KEYBOARD_SCHEMA)
            normalizer = Normalizer(db, "keyboard")
            for data in (
                product(block("甲轴", color="粉色"), block("乙轴", color="粉色"),
                        block("丙轴", color="蓝色"), shared_specs=shared),
                dict(product(shared_specs=shared), product_id="KM0002", model="复古"),
            ):
                ingest_product(db, data, normalizer, "2026-12-24T00:00:00Z")
            db.commit()
        before = self.db.read_bytes()
        pipeline.init_manifest(self.db, self.media)
        self.assertEqual(self.db.read_bytes(), before)
        return manifest.load_manifest(self.media)

    def sources(self, *rows):
        with self.csv.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["原表ID", "来源ID", "来源类型", "公开来源链接（已去参数）", "适用范围", "采集日期"])
            for index, (model, source, url) in enumerate(rows):
                writer.writerow([model, f"S{index}", source, url, "商品页", "2026-12-24"])


class TopDownStudioTest(MediaCase):
    def test_detached_switch_is_removed_without_changing_white_caps_or_framing(self):
        photo = dark_keyboard()
        draw = ImageDraw.Draw(photo)
        draw.rectangle((80, 180, 719, 419), "white")
        clean = compose_real_topdown_studio(photo)
        draw.rectangle((632, 620, 741, 729), "#86e34e")
        draw.rectangle((10, 20, 11, 21), "black")
        self.assertTrue(is_clean_white_topdown(photo))
        png = compose_real_topdown_studio(photo)
        self.assertEqual(png, clean)
        with Image.open(io.BytesIO(png)) as image:
            self.assertEqual(image.size, (960, 600))
            self.check_framing(image, 806, 336)
            self.assertEqual(image.getpixel((480, 300)), (255, 255, 255))
            self.assertEqual(image.crop((700, 480, 960, 600)).getextrema(), ((255, 255),) * 3)

    def test_rejects_detached_boards_badges_and_text_even_with_little_ink(self):
        # 主体为 720 × 300，分别卡住单块 12% 和合计 15% 的边界。
        for label, blocks in (
            ("second board", [(80, 500, 259, 643)]),
            ("two blocks", [(80, 500, 229, 607), (240, 500, 389, 607)]),
            ("wide text", [(130, 60, 169, 79), (600, 60, 639, 79)]),
            ("many words", [(80 + i * 40, 50, 95 + i * 40, 69) for i in range(7)]),
            ("inside bounds", [(722, 412, 745, 435)]),
        ):
            with self.subTest(label=label):
                photo = dark_keyboard()
                draw = ImageDraw.Draw(photo)
                if label == "inside bounds":
                    draw.rectangle((710, 400, 759, 449), "white")
                for block in blocks:
                    draw.rectangle(block, "black")
                self.assertFalse(is_clean_white_topdown(photo))
                self.assertIsNone(compose_real_topdown_studio(photo))

    def test_soft_shadow_does_not_shrink_or_offset_light_keyboard(self):
        image = Image.new("RGB", (960, 600), "white")
        draw = ImageDraw.Draw(image)
        for distance in reversed(range(49)):
            level = 155 + 2 * distance
            draw.rectangle((117, 165, 837 + distance, 465 + distance), (level,) * 3)
        draw.rectangle((117, 165, 837, 465), "#ededed")
        image.paste(keyboard().crop((48, 58, 753, 343)), (125, 173))
        with Image.open(io.BytesIO(compose_real_topdown_studio(image))) as result:
            left, top, right, bottom = result.convert("L").point(lambda v: 255 if v < 170 else 0).getbbox()
            self.assertAlmostEqual(left + right, 960, delta=4)
            self.assertAlmostEqual(top + bottom, 600, delta=4)
            self.assertAlmostEqual(right - left, 788, delta=4)
            self.assertEqual(result.getpixel((905, 300)), (255, 255, 255))

    def test_clean_cutout_preserves_light_caps_and_removes_exterior(self):
        photo = Image.new("RGB", (950, 600), "#f8f9fa")
        draw = ImageDraw.Draw(photo)
        draw.rectangle((4, 3, 5, 4), "#373739")
        draw.rectangle((105, 61, 846, 381), "#e5e6e7")
        draw.rectangle((108, 63, 109, 64), "#111111")
        photo.paste(keyboard("#f8f9fa").crop((40, 50, 761, 351)), (115, 71))
        path = self.root / "photo.png"
        photo.save(path)
        png = compose_real_topdown_studio(path)
        self.assertIsNotNone(png)
        self.assertEqual(png, compose_real_topdown_studio(photo))
        with Image.open(io.BytesIO(png)) as image:
            self.assertEqual((image.format, image.mode, image.size), ("PNG", "RGB", (960, 600)))
            self.assertEqual(image.getpixel((500, 300)), (248, 249, 250))
            self.check_framing(image, 806, 337)

    def check_framing(self, image, width, height):
        dark = image.convert("L").point(lambda v: 255 if v < 170 else 0)
        x0, y0, x1, y1 = dark.getbbox()
        self.assertAlmostEqual(x1 - x0, width, delta=2)
        self.assertAlmostEqual(y1 - y0, height, delta=2)
        self.assertAlmostEqual(x1 + x0, image.width, delta=2)
        self.assertAlmostEqual(y1 + y0, image.height, delta=2)
        exterior = image.copy()
        exterior.paste("white", (x0 - 4, y0 - 4, x1 + 4, y1 + 4))
        self.assertEqual(exterior.getextrema(), ((255, 255),) * 3)

    def test_height_cap_on_wide_canvas(self):
        png = compose_real_topdown_studio(keyboard(), width=1200, height=400)
        with Image.open(io.BytesIO(png)) as image:
            self.assertEqual(image.size, (1200, 400))
            self.check_framing(image, 747, 312)

    def test_rejects_posters_dirty_borders_and_bad_geometry(self):
        banner = keyboard()
        ImageDraw.Draw(banner).rectangle((120, 8, 639, 22), "red")
        dirty = keyboard()
        ImageDraw.Draw(dirty).line((0, 0, 799, 0), "#bbaa99")
        trapezoid = Image.new("RGB", (800, 400), "white")
        ImageDraw.Draw(trapezoid).polygon([(100, 50), (700, 50), (760, 350), (40, 350)], "#151617")
        ellipse = Image.new("RGB", (800, 400), "white")
        ImageDraw.Draw(ellipse).ellipse((40, 50, 760, 350), "black")
        desk = Image.new("RGB", (800, 400), "#ebeef2")
        desk.paste(keyboard().crop((40, 50, 761, 351)), (40, 50))
        for desc, photo in (
            ("banner", banner), ("border", dirty), ("off-white", desk),
            ("perspective", trapezoid), ("oval", ellipse),
            ("rotated", keyboard().rotate(2, fillcolor="white")),
            ("narrow", keyboard().resize((300, 160))), ("wide", keyboard().resize((800, 200))),
            ("blank", Image.new("RGB", (800, 400), "white")), ("missing", self.root / "missing.png"),
        ):
            with self.subTest(desc=desc):
                self.assertIsNone(compose_real_topdown_studio(photo))


class AcquisitionTest(MediaCase):
    def test_color_requires_case_evidence_not_switch_backplate_or_backdrop(self):
        colors = {"银色", "白色", "粉色"}
        for label in ("Anodized Navy (RGB/FR4/Silver SUS304/7000mAh)", "Pink switch",
                      "White background", "Black / White", "Pink and blue", "Silver backplate",
                      "黑色键盘 白色背景", "白色轴体", "White Keycaps"):
            self.assertIsNone(pipeline._gallery_color([label], colors), label)
        self.assertEqual(pipeline._gallery_color(["Anodized Silver (Glass/Violet Switch)"], colors), "银色")
        self.assertEqual(pipeline._gallery_color(["K75 - Pink top view"], colors), "粉色")
        self.assertEqual(pipeline._gallery_color(["樱花限定"], {"樱花限定"}), "樱花限定")

    def test_shopify_gallery_prioritizes_topdown_and_only_matches_unambiguous_colors(self):
        self.init()
        self.sources((MODEL, "品牌官网", "https://example.test/products/k75/?variant=4#pic"))
        hero = keyboard().rotate(10, fillcolor="#28282a").resize((1600, 1600))
        gallery = {
            "variants": [
                {"id": 4, "title": "Pink / Linear", "option1": "Pink", "option2": "Linear"},
                {"id": 5, "title": "Blue / Pink", "featured_image": {"src": "//cdn.test/pair.png"}},
            ],
            "images": [{"src": f"/banner-{n}.jpg"} for n in range(18)] + [
                {"src": "/hero.png"}, {"src": "/tiny.png", "width": 99, "height": 99},
                {"src": "/a.png", "alt": "Top view", "variant_ids": [4], "width": 800, "height": 400},
                {"src": "http://127.0.0.1/front.png"},
            ],
        }
        photos = {"/hero.png": encoded(hero), "/a.png": encoded(keyboard("#ffaacc")),
                  "/pair.png": encoded(keyboard().rotate(8, fillcolor="white"))}
        calls = []

        def respond(request):
            calls.append(str(request.url))
            if request.url.path == "/products/k75.json":
                return httpx.Response(200, json={"product": gallery})
            if request.url.path in photos:
                return httpx.Response(200, content=photos[request.url.path])
            return httpx.Response(404)

        def fetch():
            pipeline.fetch_photos(self.media, self.csv, transport=httpx.MockTransport(respond))
            return manifest.load_manifest(self.media)["entries"]

        entries = fetch()
        self.assertEqual(calls[:2], ["https://example.test/products/k75.json", "https://example.test/a.png"])
        self.assertLessEqual(len(calls), 17)
        self.assertFalse(any("127.0.0.1" in url or "tiny" in url for url in calls))
        best, *rest = entries[DEFAULT]["candidates"]
        self.assertTrue(best["is_topdown"])
        self.assertTrue(all(not item["is_topdown"] and item["quality_score"] < best["quality_score"]
                            for item in rest))
        self.assertEqual(len(rest), 2)
        self.assertEqual(entries[DEFAULT]["selected_photo_sha"], best["sha256"])
        self.assertEqual(entries[PINK]["selected_photo_sha"], best["sha256"])
        self.assertFalse(entries[BLUE]["candidates"])
        with manifest.edit_manifest(self.media) as data:
            data["entries"][PINK].update(manual_selection=True, selected_photo_sha=None)
            data["entries"][BLUE]["appearance_3d"]["manual_override"] = True
        gallery["variants"][1]["title"] = "Blue"
        saved = fetch()
        self.assertIsNone(saved[PINK]["selected_photo_sha"])
        self.assertFalse(saved[BLUE]["candidates"])
        self.assertEqual(saved[DEFAULT], entries[DEFAULT])

    def test_broken_gallery_falls_back_to_html_and_upgrades_legacy_candidates(self):
        self.init()
        self.sources((MODEL, "品牌官网", "https://example.test/products/k75"))
        content = encoded(keyboard())
        calls = []

        def respond(request):
            path = request.url.path
            calls.append(path)
            if path.endswith(".json"):
                return httpx.Response(200, json={"product": {"images": [None]}})
            if path.endswith("/k75"):
                return httpx.Response(200, html="".join(f'<img src="/{i}.png">' for i in range(18)))
            return httpx.Response(200, content=content) if path == "/15.png" else httpx.Response(404)

        with manifest.edit_manifest(self.media) as data:
            old = pipeline.store_photo(content, self.media, source_type="品牌官网", origin="fetched")
            old.pop("is_topdown")
            old["quality_score"] -= 28
            data["entries"][DEFAULT]["candidates"].append(old)
        pipeline.fetch_photos(self.media, self.csv, transport=httpx.MockTransport(respond))
        entry = manifest.load_manifest(self.media)["entries"][DEFAULT]
        candidate, = entry["candidates"]
        self.assertTrue(candidate["is_topdown"])
        self.assertAlmostEqual(candidate["quality_score"], old["quality_score"] + 28)
        self.assertEqual(entry["selected_photo_sha"], candidate["sha256"])
        self.assertEqual(calls[-1], "/15.png")

    def test_gallery_redirect_guard_scan_budget_and_retention(self):
        self.init()
        self.sources((MODEL, "品牌官网", "https://example.test/products/k75"),
                     (MODEL, "品牌商品页", "https://example.test/products/k75.html"))
        paths = []

        def respond(request):
            path = request.url.path
            paths.append(path)
            if path.endswith(".json"):
                return httpx.Response(302, headers={"Location": "http://127.0.0.1/private"})
            if path.startswith("/products"):
                return httpx.Response(200, html="".join(f'<img src="/photo/{path[-1]}{j}.png">' for j in range(18)))
            index = int(path.split("/")[-1][1:-4])
            if path.startswith("/photo/5") and index > 1:
                return httpx.Response(404)
            return httpx.Response(200, content=encoded(keyboard(f"#{len(paths):02x}6080").resize((400, 200))))

        pipeline.fetch_photos(self.media, self.csv, transport=httpx.MockTransport(respond))
        self.assertNotIn("/private", paths)
        self.assertNotIn("/products/k75.html.json", paths)
        self.assertEqual(sum(path.startswith("/photo/") for path in paths), 28)
        self.assertEqual(len(manifest.load_manifest(self.media)["entries"][DEFAULT]["candidates"]), 12)

    def test_priorities_and_firmware(self):
        sources = ["品牌官网", "品牌商品页", "品牌或零售商店", "RTINGS 评测摘要", "中关村在线", "太平洋产品库", "其他"]
        pages = [(source, f"https://example.test/{i}") for i, source in enumerate(sources)]
        self.sources(
            *((MODEL, source, url) for source, url in reversed(pages)),
            (MODEL, "固件布局定义", "https://example.test/firmware"),
            (MODEL, "其他", "https://github.com/org/firmware"),
        )
        self.assertEqual(pipeline.load_sources(self.csv), {MODEL: pages})

    def test_page_candidates_are_absolute_distinct_product_images(self):
        html = """
            <meta property="og:image" content="/cover.jpg">
            <meta name="twitter:image" content="//cdn.test/front.jpg">
            <script type="application/ld+json">损坏</script>
            <script type="application/ld+json">
              {"@graph":[{"@type":"Organization","image":"/office.jpg"},
                         {"@type":"Product","image":["side.jpg",{"url":"../rear.webp"}]}]}
            </script>
            <img src="/cover.jpg"><img data-src="top.png"><img src="./angle.jpg">
            <img srcset="small.jpg 100w, large.jpg 960w">
            <img src="logo.png"><img src="/icons/shop.svg"><img src="sprite.png">
            <img src="avatar.jpg"><img src="qrcode.jpg"><img src="mini.jpg" width="1">
            <img src="data:image/png;base64,AAAA"><img src="file:///private.png">
        """
        base = "https://example.test/"
        urls = pipeline.extract_image_urls(html, base + "items/k75")
        self.assertCountEqual(urls, ["https://cdn.test/front.jpg"] + [
            base + path for path in ("cover.jpg", "items/side.jpg", "rear.webp",
                                     "items/top.png", "items/angle.jpg", "items/large.jpg")
        ])

    def test_corrupt_blank_tiny_and_bad_ratio_are_not_persisted(self):
        blank = Image.new("RGB", (600, 300), "#fdfdfd")
        ImageDraw.Draw(blank).rectangle((20, 20, 580, 280), "#ffffff")
        for data in (b"bad", encoded(Image.new("RGB", (600, 300), "#334455")),
                     encoded(blank),
                     encoded(keyboard().resize((319, 180))), encoded(keyboard().resize((320, 179))),
                     encoded(keyboard().resize((1000, 200))), encoded(keyboard().resize((320, 800)))):
            with self.subTest(size=len(data)), self.assertRaises(ValueError):
                pipeline.store_photo(data, self.media)
        self.assertFalse(list(self.media.rglob("*.webp")))

    def test_webp_naming_downscale_and_scoring(self):
        for fmt, size, expected in (("PNG", (800, 400), (800, 400)), ("JPEG", (2000, 1000), (1600, 800))):
            data = encoded(keyboard().resize(size), fmt)
            photo = pipeline.store_photo(data, self.media, source_type="品牌官网", origin="fetched")
            path = self.media / "photos" / photo["filename"]
            self.assertEqual(path.name, hashlib.sha256(path.read_bytes()).hexdigest() + ".webp")
            self.assertEqual(path.stem, photo["sha256"])
            with Image.open(path) as saved:
                self.assertEqual((saved.format, saved.size), ("WEBP", expected))
            self.assertEqual((photo["width"], photo["height"], photo["aspect_ratio"]), (*expected, 2))
            other = pipeline.store_photo(data, self.media, source_type="其他", origin="fetched")
            self.assertEqual(other["sha256"], photo["sha256"])
            self.assertGreater(photo["quality_score"], other["quality_score"])
        self.assertEqual(len(list((self.media / "photos").iterdir())), 2)

    def test_mocked_fetch_retries_isolates_failures_and_deduplicates(self):
        self.init()
        self.sources((MODEL, "品牌官网", "https://example.test/k75"),
                     ("KM0002", "品牌商品页", "https://broken.test/k87"))
        calls = []
        data = encoded(keyboard())

        def respond(request):
            calls.append(request.url.path)
            if request.url.host == "broken.test":
                raise httpx.ConnectTimeout("模拟连接超时", request=request)
            if request.url.path == "/k75":
                return httpx.Response(200, html='<img src="/bad.png"><img src="/good.png">')
            if request.url.path == "/good.png":
                return httpx.Response(200, content=data, headers={"Content-Type": "image/png"})
            return httpx.Response(200, content=b"bad")

        for _ in range(2):
            with redirect_stderr(io.StringIO()) as errors:
                pipeline.fetch_photos(self.media, self.csv, transport=httpx.MockTransport(respond))
            self.assertIn("KM0002", errors.getvalue())
            entries = manifest.load_manifest(self.media)["entries"]
            self.assertIsNone(entries[manifest.entry_key("KM0002")]["selected_photo_sha"])
            self.assertIsNone(entries[PINK]["selected_photo_sha"])
            candidate, = entries[DEFAULT]["candidates"]
            self.assertEqual(candidate["origin"], "fetched")
            self.assertEqual(entries[DEFAULT]["selected_photo_sha"], candidate["sha256"])
            self.assertGreaterEqual(calls.count("/k87"), 2)

    def test_missing_source_and_redirect_to_localhost_are_skipped(self):
        self.init()
        self.sources((MODEL, "品牌官网", "https://example.test/k75"),
                     ("KM0002", "固件布局定义", "https://github.com/org/firmware"))
        calls = []

        def respond(request):
            calls.append(str(request.url))
            return httpx.Response(302, headers={"Location": "http://127.0.0.1/private.png"})

        with redirect_stderr(io.StringIO()) as errors:
            pipeline.fetch_photos(self.media, self.csv, model_ids=[MODEL, "KM0002"],
                                  transport=httpx.MockTransport(respond))
        self.assertIn("KM0002 没有可采集的商品页", errors.getvalue())
        self.assertEqual(calls, ["https://example.test/k75"])
        self.assertEqual(manifest.summary(manifest.load_manifest(self.media))["with_photo"], 0)

    def test_targeted_fetch_picks_best_and_preserves_reviewer_choices(self):
        self.init()
        self.sources((MODEL, "品牌官网", "https://example.test/k75"),
                     ("KM0002", "品牌官网", "https://example.test/k87"))
        photos = {"/small.png": encoded(keyboard().resize((400, 200))),
                  "/large.png": encoded(keyboard())}
        calls = []

        def respond(request):
            path = request.url.path
            calls.append(path)
            if path in photos:
                return httpx.Response(200, content=photos[path])
            return httpx.Response(200, html='<img src="/small.png"><img src="/large.png">')

        with patch("socket.getaddrinfo", side_effect=AssertionError("离线采集不应访问域名服务")):
            pipeline.fetch_photos(self.media, self.csv, limit=1, transport=httpx.MockTransport(respond))
            self.assertNotIn("/k87", calls)
            with manifest.edit_manifest(self.media) as data:
                entry = data["entries"][DEFAULT]
                best, other = entry["candidates"]
                self.assertEqual(best["width"], 800)
                self.assertEqual(entry["selected_photo_sha"], best["sha256"])
                best["rejected"] = True
                entry.update(selected_photo_sha=other["sha256"], status="ok", manual_selection=True)
                entry["appearance_3d"].update(case_color="#123456", manual_override=True)
            with redirect_stderr(io.StringIO()) as errors:
                pipeline.fetch_photos(self.media, self.csv, model_ids=[MODEL], transport=httpx.MockTransport(respond))
            self.assertIn("已手动保存外观", errors.getvalue())
            self.assertEqual(calls.count("/k75"), 1)
            self.assertEqual(manifest.load_manifest(self.media)["entries"][DEFAULT], entry)
            pipeline.fetch_photos(self.media, self.csv, model_ids=[MODEL], transport=httpx.MockTransport(respond),
                                  force=True)
            self.assertEqual(calls.count("/k75"), 2)
        self.assertNotIn("/k87", calls)
        saved = manifest.load_manifest(self.media)["entries"][DEFAULT]
        self.assertEqual(saved["selected_photo_sha"], other["sha256"])
        self.assertTrue(saved["candidates"][0]["rejected"])
        self.assertFalse(saved["appearance_3d"]["manual_override"])
        self.assertNotEqual(saved["appearance_3d"]["case_color"], "#123456")


class AppearanceTest(MediaCase):
    def test_switch_does_not_change_dark_key_colors_or_frontal_sampling(self):
        result = make_appearance({}, "", "G75 Pro", dark_keyboard(switch=True))
        self.assertEqual(result["mod_color"], "#303133")
        self.assertEqual(len(result["key_colors"]), 80)
        self.assertEqual(result, make_appearance({}, "", "G75 Pro", dark_keyboard()))

    def test_angled_rgb_gaps_are_not_accents_but_solid_keycaps_are(self):
        for thickness, accent in ((1, None), (2, None), (2, "#ef3725"), (2, "#ffcb24")):
            with self.subTest(thickness=thickness, accent=accent):
                photo = Image.new("RGB", (480, 420), "white")
                draw = ImageDraw.Draw(photo)
                draw.rectangle((60, 135, 419, 284), "#121416")
                draw.rectangle((75, 148, 404, 271), "#353738")
                for x in range(100, 400, 25):
                    draw.line((x, 148, x, 271), "#1be8f4", width=thickness)
                if accent:
                    draw.rectangle((76, 149, 98, 171), accent)
                result = make_appearance({}, "", "K75", photo.rotate(24, fillcolor="white"))
                self.assertEqual(result["key_colors"], {})
                if accent:
                    self.assertEqual(result["accent_color"], accent)
                else:
                    self.assertIn(result["accent_color"], ("#121416", "#353738"))

    def test_extract_rescores_cached_candidates_once_and_respects_manual_selection(self):
        self.init()
        sku = pipeline.store_photo(encoded(dark_keyboard(switch=True)), self.media)
        other = pipeline.store_photo(encoded(keyboard().rotate(10, fillcolor="white")), self.media)
        sku.update(is_topdown=False, quality_score=60.)
        other.update(is_topdown=False, quality_score=70.)
        with manifest.edit_manifest(self.media) as data:
            for key in (DEFAULT, BLUE, PINK, manifest.entry_key("KM0002")):
                row = data["entries"][key]
                row.update(candidates=[other.copy(), sku.copy()], selected_photo_sha=other["sha256"])
            data["entries"][BLUE].update(manual_selection=True, status="ok")
            data["entries"][PINK]["candidates"][1]["rejected"] = True
        updated = pipeline.extract_colors(self.media, model_ids=[MODEL])["entries"]
        best = updated[DEFAULT]["candidates"][0]
        self.assertTrue(best["is_topdown"])
        self.assertEqual(best["quality_score"], 88.)
        self.assertEqual(updated[DEFAULT]["selected_photo_sha"], sku["sha256"])
        self.assertEqual(len(updated[DEFAULT]["appearance_3d"]["key_colors"]), 87)
        self.assertEqual(updated[BLUE]["selected_photo_sha"], other["sha256"])
        self.assertEqual(updated[BLUE]["status"], "ok")
        self.assertEqual(updated[PINK]["selected_photo_sha"], other["sha256"])
        self.assertEqual(updated[manifest.entry_key("KM0002")], data["entries"][manifest.entry_key("KM0002")])
        self.assertEqual(pipeline.extract_colors(self.media, model_ids=[MODEL])["entries"], updated)

    def test_white_studio_background_invalidates_old_thumbnail(self):
        self.init()
        with manifest.edit_manifest(self.media) as data:
            entry = data["entries"][DEFAULT]
            entry["appearance_3d"]["studio_bg"] = "#faf9f5"
            entry["studio_render_sha"] = "a" * 64
            entry["studio_source"] = "render_3d"
        pipeline.extract_colors(self.media)
        updated = manifest.load_manifest(self.media)["entries"][DEFAULT]
        self.assertEqual(updated["appearance_3d"]["studio_bg"], "#ffffff")
        self.assertIsNone(updated["studio_render_sha"])
        self.assertIsNone(updated["studio_source"])

    def test_dark_rim_and_saturated_keys_resist_glare_and_ink(self):
        layout = pipeline.ROOT / "frontend/public/models/keyboard3d/layouts/ansi-75.json"
        photo = Image.new("RGB", (1000, 650), "white")
        draw = ImageDraw.Draw(photo)
        # 黑壳在柔光下有亮度起伏，约四分之一仍为原色。
        for x in range(70, 931):
            draw.line((x, 130, x, 490), "#1a1c1e" if x // 2 % 4 == 0 else "#282a2c")
        yellow = ("KC_ESC", "KC_ENT", "KC_SPC", "KC_F5", "KC_F6", "KC_F7", "KC_F8")
        for row in json.loads(layout.read_text(encoding="utf-8"))["rows"]:
            for key in row["keys"]:
                name = key["keyId"]
                color = "#44474a"
                if name in yellow:
                    color = (254, 218, 40 + 4 * yellow.index(name))
                x, y = 100 + 50 * key["x"], 150 + 50 * key["y"]
                end = x + 50 * key["w"] - 2
                draw.rectangle((x + 2, y + 2, end, y + 48), color)
                # 内区同时覆盖少量刻字和高光。
                draw.rectangle((x + 2, y + 17, end, y + 19), "black")
                draw.rectangle((x + 2, y + 27, end, y + 28), "white")
        result = make_appearance({}, "", "K75", photo)
        self.assertEqual(result["case_color"], "#1a1c1e")
        self.assertEqual(result["key_colors"]["KC_A"], "#44474a")
        self.assertEqual({result["key_colors"][k] for k in yellow}, {"#feda34"})
        self.assertEqual(result["accent_color"], "#feda34")

    def test_layout_inference_only_when_catalog_evidence_is_missing(self):
        for pct, names in (
            (60, ["K60", "RK61"]), (65, ["R65", "RK68"]),
            (75, ["Rainy 75", "AK820 Pro", "K82", "A84 Pro", "No number"]),
            (80, ["Crush 80", "V87 Pro", "GX87", "TKL"]),
            (98, ["V98", "F99", "1800 compact"]), (100, ["S104", "F108"]),
        ):
            for name in names:
                with self.subTest(model=name):
                    result = make_appearance({"layout_pct": None}, "", name)
                    self.assertEqual(result["layout_pct"], pct)
                    self.assertEqual(result["key_colors"], {})
                    self.assertEqual(make_appearance({"layout_pct": 75}, "", name)["layout_pct"], 75)

    def test_extract_rechecks_missing_catalog_layout_for_old_manifest(self):
        self.init()
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("DELETE FROM version_attributes WHERE canonical_key='layout_pct'")
            db.execute("UPDATE product_models SET model_name='Crush 80' WHERE model_id=?", (MODEL,))
            db.commit()
        with manifest.edit_manifest(self.media) as data:
            row = data["entries"][DEFAULT]
            row["model_name"] = "Crush 80"
            row["appearance_3d"]["layout_pct"] = 75
        pipeline.extract_colors(self.media, force=True)
        self.assertEqual(manifest.load_manifest(self.media)["entries"][DEFAULT]["appearance_3d"]["layout_pct"], 80)

    def test_all_layout_ids_and_unavailable_coordinates(self):
        photo = keyboard()
        for pct, count in ((60, 61), (65, 68), (75, 80), (80, 87), (98, 99), (100, 104)):
            with self.subTest(layout=pct):
                colors = make_appearance({"layout_pct": pct}, "", "K", photo)["key_colors"]
                self.assertEqual(len(colors), count)
                self.assertIn("KC_SPC", colors)
                for value in colors.values():
                    self.assertRegex(value, r"^#[a-f0-9]{6}$")
        with patch("backend.experimental_v3.media_appearance._layout", return_value=[]):
            self.assertEqual(make_appearance({}, "", "K75", photo)["key_colors"], {})

    def test_continuous_gradient_not_reduced_to_flat_palette(self):
        photo = Image.new("RGB", (840, 360), "white")
        draw = ImageDraw.Draw(photo)
        draw.rectangle((20, 30, 820, 330), "#363834")
        for i in range(15):
            for j in range(5):
                x, y = 45 + i * 50, 55 + j * 50
                draw.rectangle((x + 1, y + 1, x + 49, y + 49), (65 + i * 10, 112, 206 - i * 8))
        colors = make_appearance({}, "", "K60", photo)["key_colors"]
        gradient = [ImageColor.getrgb(colors[f"KC_{letter}"])[0] for letter in "QWERTYUIOP"]
        self.assertGreaterEqual(len(set(gradient)), 8)
        self.assertEqual(gradient, sorted(gradient))

    def test_per_key_colors_follow_layout_and_ignore_legends_and_background(self):
        layout = pipeline.ROOT / "frontend/public/models/keyboard3d/layouts/ansi-75.json"
        photo = Image.new("RGB", (1000, 650), "white")
        draw = ImageDraw.Draw(photo)
        draw.rectangle((70, 130, 930, 490), "#eeebde")
        expected = {}
        for row in json.loads(layout.read_text(encoding="utf-8"))["rows"]:
            for key in row["keys"]:
                name = key["keyId"]
                color = "#222628"
                if name in {"KC_ESC", "KC_ENT", "KC_SPC"}:
                    color = "#c1bdb2"
                elif name in {"KC_F5", "KC_F6", "KC_F7", "KC_F8", "KC_DEL", "KC_HOME", "KC_PGUP",
                              "KC_PGDN", "KC_LSFT", "KC_TAB", "KC_CAPS", "KC_LCTL", "KC_BSPC"}:
                    color = "#f4f2ec"
                expected[name] = color
                x, y = 100 + 50 * key["x"], 150 + 50 * key["y"]
                draw.rectangle((x + 2, y + 2, x + 50 * key["w"] - 2, y + 50 * key["h"] - 2), color)
                draw.rectangle((x + 9, y + 7, x + 17, y + 21), "white")
        result = make_appearance({}, "", "K75", photo)
        self.assertEqual(result["key_colors"], expected)
        self.assertEqual([result[k] for k in COLORS[:4]], ["#eeebde", "#222628", "#f4f2ec", "#c1bdb2"])
        self.assertEqual(make_appearance({}, "", "K75", photo.transpose(Image.Transpose.ROTATE_90))["key_colors"], {})

    def test_color_aliases_do_not_merge_multi_color_editions(self):
        for raw, normalized in ((" 粉 ", "粉色"), ("blue", "蓝色"), ("蓝白橙", "蓝白橙"),
                                ("未知", "__default__"), (None, "__default__")):
            with self.subTest(value=raw):
                self.assertEqual(manifest.normalize_color(raw), normalized)

    def test_read_only_init_hardware_color_deduplication_and_cli_summary(self):
        entries = self.init()["entries"]
        self.assertEqual(set(entries), {DEFAULT, PINK, BLUE, manifest.entry_key("KM0002")})
        for key, entry in entries.items():
            self.assertEqual(entry["entry_key"], key)
            self.assertEqual(datetime.fromisoformat(entry["updated_at"]).utcoffset(), timedelta(0))
            self.assertEqual(entry["status"], "missing")
            a = entry["appearance_3d"]
            self.assertEqual((a["layout_pct"], a["has_knob"], a["has_screen"], a["case_material"],
                              a["keycap_profile"], a["manual_override"]), (87, True, True, "aluminum", "oem", False))
            for name in COLORS:
                self.assertRegex(a[name], r"^#[a-fA-F0-9]{6}$")
        for folder in ("photos", "studio", "audio"):
            self.assertTrue((self.media / folder).is_dir())
        with patch.dict(os.environ, KEYMIND_MEDIA_V3_DIR=str(self.media)), redirect_stdout(io.StringIO()) as output:
            pipeline.main(["status"])
        self.assertEqual(json.loads(output.getvalue()), dict(total_entries=4, with_photo=0,
                         missing_photo=4, with_studio_render=0, manual_overrides=0))

    def test_atomic_round_trip_and_two_level_resolution(self):
        data = self.init()
        self.assertEqual(manifest.resolve_entry(data, MODEL, "粉色")[1], "none")
        for key, level, color in ((DEFAULT, "model_ref", "#123456"), (PINK, "color_match", "#f1acdc")):
            entry = data["entries"][key]
            photo = pipeline.store_photo(encoded(keyboard(color)), self.media)
            entry["candidates"].append(photo)
            entry["selected_photo_sha"] = photo["sha256"]
            entry["status"] = "ok"
            manifest.save_manifest(self.media, data)
            self.assertEqual(manifest.load_manifest(self.media), data)
            self.assertEqual(manifest.resolve_entry(data, MODEL, "粉色"), (entry, level))
        self.assertEqual(manifest.resolve_entry(data, MODEL, "蓝色"), (data["entries"][DEFAULT], "model_ref"))
        self.assertEqual(manifest.resolve_entry(data, MODEL, " Pink "), (data["entries"][PINK], "color_match"))
        self.assertEqual(manifest.resolve_entry(data, MODEL, "粉"), (data["entries"][PINK], "color_match"))
        files = set(self.media.iterdir())
        with patch("os.replace", side_effect=PermissionError), self.assertRaises(PermissionError):
            manifest.save_manifest(self.media, {"entries": {}})
        self.assertEqual(manifest.load_manifest(self.media), data)
        self.assertEqual(set(self.media.iterdir()), files)

    def test_strict_media_name(self):
        stem = "a" * 64
        self.assertTrue(manifest.validate_media_name(stem + ".webp"))
        for invalid in ("../" + stem, "..\\" + stem, stem[1:], "g" + stem[1:], stem + "f"):
            self.assertFalse(manifest.validate_media_name(invalid + ".webp"))
        for suffix in (".exe", ".webp.bak", ".webp\n", ".webp:stream"):
            self.assertFalse(manifest.validate_media_name(stem + suffix))

    def test_extracted_palette_is_deterministic_and_contrasts(self):
        a = make_appearance({}, "粉色", "K75", keyboard())
        self.assertEqual(a, make_appearance({}, "粉色", "K75", keyboard()))
        self.assertEqual(len({a[name] for name in COLORS[:4]}), 4)
        r, g, b = ImageColor.getrgb(a["alpha_color"])
        self.assertGreater(b, max(r, g))
        r, g, b = ImageColor.getrgb(a["accent_color"])
        self.assertGreater(r, max(g, b))
        fallback = {color: make_appearance({}, color, "K75") for color in ("粉色", "蓝色", "白色", "黑色")}
        self.assertNotEqual(fallback["粉色"]["case_color"], fallback["蓝色"]["case_color"])
        self.assertGreater(luminance(fallback["白色"]["alpha_color"]), luminance(fallback["黑色"]["alpha_color"]))
        for palette in [a, *fallback.values()]:
            dark, light = sorted(luminance(palette[key]) for key in ("alpha_color", "legend_color"))
            self.assertGreaterEqual((light + .05) / (dark + .05), 4.5)


class ReviewTest(MediaCase):
    def setUp(self):
        super().setUp()
        self.init()
        self.client = self.local_client(self.media)

    def local_client(self, media, host="127.0.0.1"):
        app = create(SimpleNamespace(by_id={}), None, None, None, None, self.root / "dist",
                     media_review_dir=media)
        return self.enterContext(TestClient(app, base_url=LOCAL, client=(host, 50000)))

    def post(self, route, key=DEFAULT, **params):
        return self.client.post(f"{API}/{route}", json={"entryKey": key, **params})

    def upload(self, color="#6c97d4"):
        b64 = base64.b64encode(encoded(keyboard(color))).decode()
        response = self.post("upload", filename="键盘.png", dataBase64=b64)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["entry"]

    def test_disabled_routes_unregistered(self):
        (self.root / "dist").mkdir()
        client = self.local_client(None)
        for path in (PAGE, API + "/entries", API + "/photo/a.webp"):
            self.assertEqual(client.get(path).status_code, 404)
        for name in ("upload", "select", "reject", "appearance", "studio-prefer"):
            self.assertEqual(client.post(f"{API}/{name}", json={}).status_code, 404)

    def test_local_studio_preference_clears_only_changed_cover_without_generation(self):
        sha = self.upload()["selected_photo_sha"]
        with manifest.edit_manifest(self.media) as data:
            row = data["entries"][DEFAULT]
            row.pop("studio_prefer")
            row.update(studio_source="ai_topdown", studio_render_sha="a" * 64,
                       ai_topdown_model="mock", ai_topdown_source_sha=sha)
        self.assertIn("AI 转正俯拍", self.client.get(PAGE).text)
        remote = self.local_client(self.media, "192.0.2.1")
        self.assertEqual(remote.post(API + "/studio-prefer", json={}).status_code, 403)
        self.assertEqual(self.post("studio-prefer", studioPrefer="bogus").status_code, 422)
        with patch("backend.experimental_v3.topdown_ai.make_generator") as generate:
            entry = self.post("studio-prefer", studioPrefer="auto").json()["entry"]
            self.assertEqual(entry["studio_render_sha"], "a" * 64)
            for prefer in ("render_3d", "ai_topdown", "real_topdown", "auto"):
                entry = self.post("studio-prefer", studioPrefer=prefer).json()["entry"]
                self.assertEqual(entry["studio_prefer"], prefer)
                self.assertEqual(entry["selected_photo_sha"], sha)
                for key in ("studio_render_sha", "studio_source", "ai_topdown_source_sha", "ai_topdown_model"):
                    self.assertIsNone(entry[key])
            generate.assert_not_called()

    def test_local_only_origin_and_json_guards(self):
        self.assertEqual(self.local_client(self.media, "192.0.2.1").get(PAGE).status_code, 403)
        for headers in ({"Host": "example.test"}, {"Origin": "https://example.test"},
                        {"Origin": "https://127.0.0.1:8788"},
                        {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}):
            with self.subTest(headers=headers):
                self.assertEqual(self.client.get(API + "/entries", headers=headers).status_code, 403)
                self.assertEqual(self.client.post(API + "/select", json={"entryKey": DEFAULT, "sha256": None},
                                                  headers=headers).status_code, 403)
        self.assertEqual(self.client.post(API + "/upload", content=b"{}").status_code, 403)

    def test_backfill_badges_and_search_metadata(self):
        self.upload()
        with manifest.edit_manifest(self.media) as data:
            entry = data["entries"][DEFAULT]
            entry.update(manual_selection=False, status="needs_review")
            entry["candidates"][0].update(origin="web_search", search_query="K87 机械键盘 白底 官图")
        page = self.client.get(PAGE).text
        for text in ("搜索补源 · 待核对型号", "本地导入", "search_query"):
            self.assertIn(text, page)
        self.assertIn(entry, self.client.get(API + "/entries").json()["entries"])

    def test_html_listing_upload_and_photo_safety(self):
        page = self.client.get(PAGE, headers={"Origin": LOCAL, "Sec-Fetch-Site": "same-origin"})
        self.assertEqual(page.status_code, 200)
        self.assertIn("text/html", page.headers["Content-Type"])
        self.assertIn("配色", page.text)
        self.assertIn('type="file"', page.text)
        entry = self.upload()
        candidate, = entry["candidates"]
        sha = candidate["sha256"]
        self.assertEqual((entry["status"], entry["selected_photo_sha"], candidate["origin"]), ("ok", sha, "uploaded"))
        response = self.client.get(API + "/photo/" + candidate["filename"])
        self.assertEqual(response.headers["Content-Type"], "image/webp")
        self.assertEqual(hashlib.sha256(response.content).hexdigest(), sha)
        with Image.open(io.BytesIO(response.content)) as photo:
            expected = make_appearance({"layout_pct": 87, "has_knob": True}, "粉色", "K87", photo)
        self.assertEqual(entry["appearance_3d"]["alpha_color"], expected["alpha_color"])
        listing = self.client.get(API + "/entries").json()
        self.assertIn(entry, listing["entries"])
        self.assertEqual(listing["summary"]["with_photo"], 1)
        for path in ("%2e%2e%2fmanifest.json", "%2e%2e%5cmanifest.json", sha + ".exe", sha + ".wav", "a" * 64 + ".webp"):
            self.assertEqual(self.client.get(API + "/photo/" + path).status_code, 404)

    def test_select_reject_restore_and_clear(self):
        sha = self.upload()["selected_photo_sha"]
        self.assertEqual(self.post("select", sha256="a" * 64).status_code, 404)
        self.assertEqual(self.post("select", key="未知", sha256=sha).status_code, 404)
        rejected = self.post("reject", sha256=sha, rejected=True).json()["entry"]
        self.assertIsNone(rejected["selected_photo_sha"])
        self.assertTrue(rejected["candidates"][0]["rejected"])
        self.assertEqual(self.post("select", sha256=sha).status_code, 422)
        self.assertEqual(self.post("reject", sha256=sha, rejected=False).status_code, 200)
        self.assertEqual(self.post("select", sha256=sha).json()["entry"]["selected_photo_sha"], sha)
        self.assertEqual(self.post("select", key=PINK, sha256=sha).json()["entry"]["selected_photo_sha"], sha)
        self.assertEqual(self.post("select", sha256=None).json()["entry"]["status"], "missing")
        entries = manifest.load_manifest(self.media)["entries"]
        self.assertIsNone(entries[DEFAULT]["selected_photo_sha"])
        self.assertEqual(entries[PINK]["selected_photo_sha"], sha)

    def test_reupload_repairs_damaged_webp_without_duplicate(self):
        entry = self.upload()
        candidate, = entry["candidates"]
        path = self.media / "photos" / candidate["filename"]
        original = path.read_bytes()
        path.write_bytes(b"!" * len(original))
        repaired = self.upload()
        self.assertEqual(repaired["candidates"], [candidate])
        self.assertEqual(repaired["status"], "ok")
        self.assertEqual(path.read_bytes(), original)

    def test_repeat_fetch_preserves_explicit_missing_and_rejection(self):
        self.sources((MODEL, "品牌官网", "https://example.test/k75"))
        data = encoded(keyboard())

        def respond(request):
            if request.url.path == "/k75":
                return httpx.Response(200, html='<meta property="og:image" content="/board.png">')
            return httpx.Response(200, content=data)

        def fetch():
            pipeline.fetch_photos(self.media, self.csv, model_ids=[MODEL], transport=httpx.MockTransport(respond))
            return manifest.load_manifest(self.media)["entries"][DEFAULT]

        sha = fetch()["selected_photo_sha"]
        self.assertIsNotNone(sha)
        self.assertEqual(self.post("select", sha256=None).status_code, 200)
        self.assertIsNone(fetch()["selected_photo_sha"])
        self.assertEqual(self.post("reject", sha256=sha, rejected=True).status_code, 200)
        saved = fetch()
        self.assertEqual((saved["selected_photo_sha"], saved["status"]), (None, "missing"))
        candidate, = saved["candidates"]
        self.assertTrue(candidate["rejected"])

    def test_sync_and_extraction_are_idempotent_with_and_without_override(self):
        sha = self.upload()["selected_photo_sha"]
        self.assertEqual(self.post("appearance", key=BLUE, appearance3d={"mod_color": "#faf9f5"}).status_code, 200)
        filename = sha + ".webp"
        (self.media / "studio" / filename).write_bytes((self.media / "photos" / filename).read_bytes())
        with manifest.edit_manifest(self.media) as data:
            data["entries"][DEFAULT]["studio_render_sha"] = sha
        for _ in range(2):
            pipeline.init_manifest(self.db, self.media)
            pipeline.extract_colors(self.media)
            self.assertEqual(manifest.load_manifest(self.media), data)

    def test_changing_photos_invalidates_real_studio_even_with_identical_palette(self):
        first = self.upload()
        # 仅改变键盘外的少量像素，逐键取色不变，但主图摘要变化。
        other = keyboard()
        ImageDraw.Draw(other).rectangle((2, 2, 10, 10), "#eeeeee")
        with manifest.edit_manifest(self.media) as data:
            data["entries"][DEFAULT].update(studio_render_sha="b" * 64, studio_source="real_topdown")
        image = base64.b64encode(encoded(other)).decode()
        after = self.post("upload", filename="other.png", dataBase64=image).json()["entry"]
        self.assertNotEqual(after["selected_photo_sha"], first["selected_photo_sha"])
        self.assertEqual(after["appearance_3d"], first["appearance_3d"])
        self.assertIsNone(after["studio_render_sha"])
        self.assertIsNone(after["studio_source"])

    def test_corrupt_upload_invalid_colors_and_enums_leave_manifest_intact(self):
        before = manifest.load_manifest(self.media)
        for value in ("%%%!", base64.b64encode(b"bad").decode()):
            self.assertEqual(self.post("upload", filename="x.jpg", dataBase64=value).status_code, 422)
        for invalid in ({"mod_color": "#abcd"}, {"case_color": "#ffxxff"}, {"has_knob": "false"},
                        {"case_material": "iron"}, {"keycap_profile": "none"}, {"layout_pct": 901}):
            self.assertEqual(self.post("appearance", appearance3d=invalid).status_code, 422)
        self.assertEqual(manifest.load_manifest(self.media), before)

    def test_manual_appearance_is_preserved_until_force(self):
        custom = dict(alpha_color="#123456", studio_bg="#d8dde0", case_material="wood", layout_pct=75, has_knob=False)
        result = self.post("appearance", appearance3d=custom).json()
        a = result["entry"]["appearance_3d"]
        self.assertTrue(a["manual_override"])
        self.assertEqual(result["summary"]["manual_overrides"], 1)
        self.assertEqual({k: a[k] for k in custom}, custom)
        self.assertEqual(self.upload()["appearance_3d"], a)
        pipeline.init_manifest(self.db, self.media)
        pipeline.extract_colors(self.media)
        self.assertEqual(manifest.load_manifest(self.media)["entries"][DEFAULT]["appearance_3d"], a)
        pipeline.extract_colors(self.media, force=True)
        new = manifest.load_manifest(self.media)["entries"][DEFAULT]["appearance_3d"]
        self.assertFalse(new["manual_override"])
        self.assertNotEqual(new["alpha_color"], a["alpha_color"])
        self.assertEqual(new["studio_bg"], "#ffffff")

    def test_case_edits_keep_key_colors_but_manual_key_edits_replace_them(self):
        original = self.upload()["appearance_3d"]["key_colors"]
        self.assertTrue(original)
        for field, value, expected in (("case_material", "wood", original), ("alpha_color", "#cafeef", {})):
            result = self.post("appearance", appearance3d={field: value}).json()["entry"]["appearance_3d"]
            self.assertEqual(result["key_colors"], expected)
