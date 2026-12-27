"""L0 搜图与历史图导入。仅用临时目录、模拟网络和合成图片。"""

import io
import json
import os
import unittest
from contextlib import redirect_stdout
from html import escape
from unittest.mock import patch

import httpx
from PIL import Image, ImageDraw

from backend.experimental_v3 import media_manifest as manifest
from backend.experimental_v3 import media_pipeline as pipeline
from backend.experimental_v3 import media_search as search
from backend.experimental_v3.media_appearance import make_appearance
from backend.test_media_v3 import MediaCase, encoded, keyboard


def bing_html(*items):
    return "".join(f'<a class="iusc item" m="{escape(json.dumps(item))}"></a>' for item in items)


class SearchTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            "KEYMIND_IMAGE_SEARCH_PROVIDER": "", "KEYMIND_IMAGE_SEARCH_API_KEY": "",
        }))
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("禁止联网")))

    def test_queries(self):
        self.assertEqual(search.build_search_queries("狼蛛 (AULA)", "F75 Pro"), [
            "AULA F75 Pro mechanical keyboard top view white background",
            "狼蛛 F75 Pro 机械键盘 正面 俯拍 白底 官图",
            "AULA F75 Pro mechanical keyboard product photo",
        ])
        self.assertEqual(len(search.build_search_queries("KBDFans", "Odin75")), 2)
        self.assertEqual(search.build_search_queries("Madlions (疯狂狮子)", "MAD68 Pro")[0].split()[0],
                         "Madlions")
        for brand, name in (("VGN", "霓虹 68"), ("醉鹿", "G60")):
            first, chinese, last = search.build_search_queries(brand, name, "太空灰")
            self.assertIn(brand + " " + name, chinese)
            self.assertIn("俯拍", chinese)
            self.assertTrue(all("太空灰" in q for q in (first, chinese, last)))

    def test_api_adapters_and_key_privacy(self):
        url, page = "https://cdn.test/1.jpg", "https://board.test/item"
        fixtures = {
            "serper": ("POST", "google.serper.dev", {"images": [
                dict(imageUrl=url, link=page, title="F75", imageWidth=800, imageHeight=400)]}),
            "serpapi": ("GET", "serpapi.com", {"images_results": [
                dict(original=url, link=page, title="F75", original_width=800, original_height=400)]}),
            "tavily": ("POST", "api.tavily.com", {"images": [dict(url=url, description="F75"), url]}),
            "bing": ("GET", "api.bing.microsoft.com", {"value": [
                dict(contentUrl=url, hostPageUrl=page, name="F75", width=800, height=400)]}),
            "brave": ("GET", "api.search.brave.com", {"results": [
                dict(properties=dict(url=url, width=800, height=400), url=page, title="F75")]}),
        }
        token = os.urandom(16).hex()
        os.environ["KEYMIND_IMAGE_SEARCH_API_KEY"] = token
        for provider, (method, host, data) in fixtures.items():
            def respond(request):
                self.assertEqual((request.method, request.url.host), (method, host))
                if method == "POST":
                    body = json.loads(request.content)
                    self.assertEqual(body.get("q") or body.get("query"), "F75")
                    if provider == "tavily":
                        self.assertTrue(body["include_images"])
                else:
                    self.assertEqual(request.url.params["q"], "F75")
                if provider == "serpapi":
                    self.assertEqual(request.url.params["engine"], "google_images")
                    self.assertTrue(request.url.params["api_key"] == token)
                else:
                    self.assertTrue(any(token in val for val in request.headers.values()))
                return httpx.Response(200, json=data)

            with self.subTest(provider=provider), self.assertLogs("httpx", "INFO") as logs:
                hits = search.search_images("F75", provider=None if provider == "serper" else provider,
                                            transport=httpx.MockTransport(respond))
                hit, = hits
                self.assertEqual((hit.url, hit.title), (url, "F75"))
                if provider != "tavily":
                    self.assertEqual((hit.source_page_url, hit.width, hit.height), (page, 800, 400))
                self.assertTrue(token not in str(logs.output) + str(hit))

    def test_public_parser_and_limits(self):
        def respond(request):
            self.assertEqual(request.url.host, "www.bing.com")
            self.assertEqual(request.url.params["q"], "霓虹 68")
            self.assertEqual(request.url.params["form"], "HDRSC3")
            item = dict(murl="https://img.test/1.png", purl="https://shop.test/board", t="霓虹 68", w="800", h=400)
            return httpx.Response(200, html='<a class="iusc" m="bad">' + bing_html(
                {}, item, item, dict(murl="https://img.test/2.png")))
        hit, = search.search_images("霓虹 68", limit=1, transport=httpx.MockTransport(respond))
        self.assertEqual((hit.title, hit.width, hit.height), ("霓虹 68", 800, 400))
        self.assertEqual(hit.source_page_url, "https://shop.test/board")
        self.assertEqual(hit.url, "https://img.test/1.png")

    def test_rejects_private_images_and_redirects(self):
        private = ("127.0.0.1", "10.0.0.1", "169.254.169.254", "localhost", "printer.local", "[::1]")
        for host in private:
            def respond(request):
                self.assertEqual(request.url.host, "www.bing.com")
                return httpx.Response(302, headers={"location": f"http://{host}/"})
            self.assertEqual(search.search_images("F75", transport=httpx.MockTransport(respond)), [])
        html = bing_html(*(dict(murl=f"http://{host}/F75.png") for host in private))
        self.assertEqual(search.search_images("F75", transport=httpx.MockTransport(
            lambda r: httpx.Response(200, html=html))), [])

    def test_search_spacing_includes_retries(self):
        times = []
        now = [80.0]

        def respond(request):
            times.append(now[0])
            return httpx.Response(503 if len(times) == 1 else 200, html="")

        with patch("httpx.HTTPTransport.handle_request", side_effect=respond), \
                patch("socket.getaddrinfo", return_value=[(0, 0, 0, 0, ("1.1.1.1", 443))]), \
                patch("time.monotonic", side_effect=lambda: now[0]), \
                patch("time.sleep", side_effect=lambda seconds: now.__setitem__(0, now[0] + seconds)), \
                patch.object(search, "_last_request", 0):
            for _ in range(2):
                search.search_images("F75", rate_limit_sec=0)
        self.assertEqual(len(times), 3)
        self.assertTrue(all(b - a >= 1.5 for a, b in zip(times, times[1:])))

    def test_color_evidence_ignores_background_and_other_editions(self):
        hits = [search.SearchHit(f"https://img.test/{i}.jpg", title) for i, title in enumerate((
            "F75 Pro Pink white background", "F75 Pro 黑色", "F75 Pro", "F75 Pro 粉色侧刻"))]
        for key, index in (("粉色", 0), ("粉色侧刻", 3)):
            self.assertEqual(search.rank_hits(hits, "F75 Pro", color_key=key,
                                              colors={"粉色", "黑色", "粉色侧刻"}), [hits[index]])

    def test_domain_and_variant_ranking(self):
        def hit(host, title, page=""):
            return search.SearchHit(f"https://{host}/board.png", title, page)

        trusted = hit("cdn.shopify.com", "AULA F75 PRO")
        generic = hit("shop.test", "AULA F75 Pro")
        blocked = [hit(site + ".com", "F75 Pro") for site in (
            "shutterstock", "gettyimages", "istockphoto", "123rf", "dreamstime", "alamy",
            "depositphotos", "vecteezy", "goofish", "xianyu", "mercari", "ebay")]
        self.assertEqual(search.rank_hits([generic, *blocked, trusted], "F75 Pro"), [trusted, generic])
        for name, good, bad in (
            ("F75 Pro", "F75-Pro", ["F75", "F87 Pro", "F99", "F75 Pro Max"]),
            ("F75", "F75", ["F75 Pro", "F750"]),
            ("MAD68 Pro", "MAD68PRO", ["MAD68 HE", "MAD60 HE"]),
            ("Odin75", "Odin 75", ["Odin V2", "Tofu65"]),
            ("G60", "G60", ["A75", "G65"]),
            ("霓虹 68", "霓虹68", ["闪电68"]),
        ):
            with self.subTest(name=name):
                correct = hit("shop.test", "Keyboard", "https://shop.test/" + good)
                wrong = [hit("rtings.com", title) for title in bad]
                self.assertEqual(search.rank_hits(wrong + [correct], name), [correct])

    def test_conflicting_links_and_promo_results(self):
        for name, hit in (
            ("F75 Pro", search.SearchHit("https://shop.test/F87-Pro.jpg", "AULA F75 Pro")),
            ("MAD68 Pro", search.SearchHit("https://img.test/1.jpg", "MAD68 Pro", "https://shop.test/MAD68-HE")),
            ("MAD68 Pro", search.SearchHit("https://img.test/2.jpg", "MAD68 Pro",
                                           "https://shop.test/keyboard-MAD60HEFlagshipWhite/dp/123")),
            ("MAD68 Pro", search.SearchHit("https://am.zdmimg.com/3.jpg", "MAD68 Pro",
                                           "https://post.smzdm.com/p/article/")),
            ("F75 Pro", search.SearchHit("https://img.test/1.jpg", "F75 Pro F99 Pro")),
            ("A75", search.SearchHit("https://img.test/1.jpg", "VGN A75 产品参数表")),
            ("Odin75", search.SearchHit("https://kbdfans.com/1.jpg", "Odin 75 keyboard",
                                        "https://shop.test/odin-75-keyboard-kbdfans-taco-75-keyboard-kit")),
        ):
            with self.subTest(hit=hit):
                self.assertFalse(search.rank_hits([hit], name))

    def test_dns_private_address_and_image_size_cap(self):
        records = [(0, 0, 0, 0, (ip, 80)) for ip in ("1.1.1.1", "10.0.0.1")]
        with patch("socket.getaddrinfo", return_value=records), httpx.Client(transport=httpx.MockTransport(
                lambda r: self.fail("混合公网和私网解析必须阻止"))) as client:
            self.assertIsNone(pipeline._Downloader(client, False).read("https://cdn.test/1", 1024))
        body = b"x" * (pipeline.MAX_IMAGE_BYTES + 1)
        with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=body))) as client:
            self.assertIsNone(pipeline._Downloader(client, True).read("https://cdn.test/1", pipeline.MAX_IMAGE_BYTES))

    def test_api_redirect_and_size_caps(self):
        os.environ["KEYMIND_IMAGE_SEARCH_API_KEY"] = os.urandom(16).hex()
        calls = []

        def redirect(request):
            calls.append(request.url.host)
            return httpx.Response(302, headers={"location": "https://other.test/key"})

        self.assertEqual(search.search_images("K75", transport=httpx.MockTransport(redirect)), [])
        self.assertEqual(calls, ["google.serper.dev"])
        html = bing_html(dict(t="K75", murl="https://brand.test/K75")) + " " * pipeline.MAX_PAGE_BYTES
        self.assertFalse(search.search_images("K75", provider="public", transport=httpx.MockTransport(
            lambda r: httpx.Response(200, html=html))))


class BackfillTest(MediaCase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ, {
            "KEYMIND_IMAGE_SEARCH_PROVIDER": "", "KEYMIND_IMAGE_SEARCH_API_KEY": "",
        }))
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("禁止联网")))
        self.folder = self.root / "album"
        self.folder.mkdir()
        self.sources(("KM0001", "品牌官网", "https://brand.test/f75"))
        self.photo = encoded(keyboard())
        with manifest.edit_manifest(self.media) as data:
            for i, name in enumerate(("F75", "F75 Pro", "MAD68 Pro", "MAD68 HE", "AK820", "AK820 Pro",
                                      "A75", "A75"), 1):
                model = f"KM{i:04}"
                brand = {7: "VGN", 8: "醉鹿 (DrunkDeer)"}.get(i, "狼蛛 (AULA)")
                for color in ([manifest.DEFAULT_COLOR, "粉色", "太空灰"] if i == 2 else [manifest.DEFAULT_COLOR]):
                    entry = manifest.new_entry(model, brand, name, color, make_appearance({}, color, name))
                    data["entries"][entry["entry_key"]] = entry

    def entry(self, num, color=manifest.DEFAULT_COLOR):
        return manifest.load_manifest(self.media)["entries"][manifest.entry_key(f"KM{num:04}", color)]

    def test_import_matching_and_dedup(self):
        for path in ("F75-Pro/pink/顶视.JPG", "F75Pro_pink.png", "km0002/太空灰_2.webp",
                     "AULA F75 Pro.jpeg", "MAD68_HE.gif", "AK820Pro.png", "VGN/A75.jpg", "km0003_F75.png",
                     "A75.png", "F750.png", "F75_AK820Pro.png", "KM0009_F75.jpg", ".git/F75.png", "F75.txt"):
            dest = self.folder / path
            dest.parent.mkdir(exist_ok=True, parents=True)
            dest.write_bytes(self.photo)
        (self.folder / "F75.png").write_bytes(b"bad")
        with redirect_stdout(io.StringIO()) as out:
            pipeline.main(["import-local", "--media-dir", str(self.media), "--dir", str(self.folder)])
        self.assertEqual(json.loads(out.getvalue()), dict(scanned=13, matched=9, imported=7, unmatched=4, skipped=2))
        for number, color in [(2, "粉色"), (2, "太空灰"), *((i, manifest.DEFAULT_COLOR) for i in (2, 3, 4, 6, 7))]:
            entry = self.entry(number, color)
            candidate, = entry["candidates"]
            self.assertEqual((candidate["origin"], candidate["source_url"]), ("local_import", ""))
            self.assertEqual(entry["status"], "needs_review")
            self.assertTrue(candidate["is_topdown"])
            self.assertEqual(entry["selected_photo_sha"], candidate["sha256"])
        for i in (1, 5, 8):
            self.assertFalse(self.entry(i)["candidates"])
        self.assertEqual(pipeline.import_local_photos(self.folder, self.media)["imported"], 0)

    def test_manual_locks_and_force(self):
        with manifest.edit_manifest(self.media) as data:
            data["entries"][manifest.entry_key("KM0001")]["manual_selection"] = True
            data["entries"][manifest.entry_key("KM0002")]["appearance_3d"]["manual_override"] = True
        for name in ("F75.png", "F75 Pro.png"):
            (self.folder / name).write_bytes(self.photo)
        self.assertEqual(pipeline.import_local_photos(self.folder, self.media)["skipped"], 2)
        pipeline.search_fetch_photos(self.media, self.csv, model_ids=["KM0001", "KM0002"],
                                     transport=httpx.MockTransport(lambda req: self.fail("人工锁未生效")))
        self.assertTrue(self.entry(1)["manual_selection"])
        self.assertTrue(self.entry(2)["appearance_3d"]["manual_override"])
        self.assertEqual(pipeline.import_local_photos(self.folder, self.media, force=True)["imported"], 2)
        self.assertFalse(self.entry(1).get("manual_selection"))
        self.assertFalse(self.entry(2)["appearance_3d"]["manual_override"])

    def test_import_does_not_follow_links(self):
        original = self.root / "outside.png"
        original.write_bytes(self.photo)
        try:
            (self.folder / "F75.png").symlink_to(original)
        except OSError:
            # Windows 受限账号可能没有创建符号链接的权限。
            with patch("pathlib.Path.is_symlink", return_value=True), self.assertRaises(ValueError):
                pipeline.import_local_photos(self.folder, self.media)
        else:
            self.assertEqual(pipeline.import_local_photos(self.folder, self.media)["scanned"], 0)

    def test_rechecks_locks_at_write_and_force_can_reselect(self):
        def respond(request):
            if request.url.host == "www.bing.com":
                return httpx.Response(200, html=bing_html(dict(murl="https://img.test/1.png", t="F75")))
            with manifest.edit_manifest(self.media) as data:
                data["entries"][manifest.entry_key("KM0001")]["manual_selection"] = True
            return httpx.Response(200, content=self.photo)

        for force in (False, True):
            pipeline.search_fetch_photos(self.media, self.csv, model_ids=["KM0001"], force=force,
                                         transport=httpx.MockTransport(respond))
            entry = self.entry(1)
            self.assertEqual(bool(entry["candidates"]), force)
            self.assertEqual(bool(entry.get("manual_selection")), not force)
        self.assertEqual(self.entry(1)["status"], "needs_review")

    def test_rejection_survives_reimport_and_repeated_search(self):
        old = pipeline.store_photo(self.photo, self.media)
        with manifest.edit_manifest(self.media) as data:
            data["entries"][manifest.entry_key("KM0001")]["candidates"] = [dict(old, rejected=True)]
        (self.folder / "F75.png").write_bytes(self.photo)
        self.assertEqual(pipeline.import_local_photos(self.folder, self.media)["skipped"], 1)
        self.assertIsNone(self.entry(1)["selected_photo_sha"])

        def respond(request):
            if request.url.host == "www.bing.com":
                return httpx.Response(200, html=bing_html(*(dict(murl=f"https://img.test/{i}", t="F75")
                                                         for i in (1, 2))))
            return httpx.Response(200, content=self.photo if request.url.path == "/1" else encoded(keyboard("#ab1111")))

        for _ in range(2):
            pipeline.search_fetch_photos(self.media, self.csv, model_ids=["KM0001"], transport=httpx.MockTransport(respond))
        entry = self.entry(1)
        self.assertEqual(len(entry["candidates"]), 2)
        self.assertNotEqual(entry["selected_photo_sha"], old["sha256"])
        self.assertTrue(next(c for c in entry["candidates"] if c["sha256"] == old["sha256"])["rejected"])

    def test_early_stop_and_metadata(self):
        calls = []

        def respond(request):
            calls.append(request.url)
            if request.url.host == "www.bing.com":
                return httpx.Response(200, html=bing_html(
                    dict(murl="https://img.test/sibling.jpg", t="F87 Pro"),
                    dict(murl="https://img.test/1.png", t="AULA F75 Pro", purl="https://brand.test/F75-Pro"),
                    dict(murl="https://img.test/2.png", t="F75 Pro")))
            return httpx.Response(200, content=self.photo)

        pipeline.search_fetch_photos(self.media, self.csv, model_ids=["KM0002"],
                                     transport=httpx.MockTransport(respond))
        self.assertEqual([u.path for u in calls], ["/images/search", "/1.png"])
        entry = self.entry(2)
        photo, = entry["candidates"]
        self.assertEqual(photo["search_query"], calls[0].params["q"])
        self.assertEqual(photo["source_page_url"], "https://brand.test/F75-Pro")
        self.assertEqual((photo["origin"], photo["source_type"]), ("web_search", "图片搜索补源"))
        self.assertTrue(photo["is_topdown"])
        self.assertEqual((entry["selected_photo_sha"], entry["status"]), (photo["sha256"], "needs_review"))

    def test_search_rejects_portrait_specs_and_square_adverts(self):
        poster = Image.new("RGB", (800, 800), "white")
        poster.paste(keyboard(), (0, 200))
        for y in (70, 710):
            ImageDraw.Draw(poster).rectangle((100, y, 700, y + 25), fill="black")
        for image in [poster, poster.resize((500, 900))]:
            with self.assertRaises(ValueError):
                pipeline.store_photo(encoded(image), self.media, origin="web_search")
        self.assertTrue(pipeline.store_photo(encoded(poster), self.media, origin="local_import"))

    def test_bad_download_falls_back_and_checks_image_redirect(self):
        queries = []

        def respond(request):
            if request.url.host == "www.bing.com":
                queries.append(request.url.params["q"])
                return httpx.Response(200, html=bing_html(dict(murl=f"https://img.test/{len(queries)}", t="F75")))
            self.assertEqual(request.url.host, "img.test")
            if request.url.path == "/1":
                return httpx.Response(302, headers={"location": "http://10.0.0.1/private"})
            return httpx.Response(200, content=self.photo if request.url.path == "/3" else b"bad")

        pipeline.search_fetch_photos(self.media, self.csv, model_ids=["KM0001"],
                                     transport=httpx.MockTransport(respond))
        self.assertEqual(queries, search.build_search_queries("狼蛛 (AULA)", "F75"))
        self.assertIn("product photo", self.entry(1)["candidates"][0]["search_query"])

    def test_target_filters(self):
        def queries(**options):
            calls = []

            def respond(request):
                calls.append(request.url.params["q"])
                return httpx.Response(200, html="")
            pipeline.search_fetch_photos(self.media, self.csv, transport=httpx.MockTransport(respond), **options)
            return [q for q in calls if "top view" in q]

        self.assertIn(" F75 ", queries(missing_only=True, limit=1)[0])
        photo = pipeline.store_photo(self.photo, self.media)
        with manifest.edit_manifest(self.media) as data:
            for key in ("KM0001::__default__", "KM0002::__default__", "KM0002::粉色"):
                data["entries"][key].update(candidates=[photo], selected_photo_sha=photo["sha256"])
        self.assertIn("F75 Pro", queries(missing_only=True, limit=1)[0])
        self.assertEqual(len(queries(model_ids=["KM0001"], missing_only=True)), 1)
        self.assertFalse(queries(model_ids=["KM0001"], no_topdown_only=True))
        top = queries(model_ids=["KM0002"], no_topdown_only=True, include_colors=True)
        self.assertEqual(len(top), 1)
        self.assertIn("太空灰", top[0])

    def test_l1_never_searches(self):
        with patch.object(search, "search_images") as request:
            pipeline.fetch_photos(self.media, self.csv, limit=1,
                                  transport=httpx.MockTransport(lambda r: httpx.Response(200, html="")))
        request.assert_not_called()
