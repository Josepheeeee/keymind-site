"""用离线响应样本核对三平台结构、异常分类和浏览器隔离。"""
import asyncio
import http.cookiejar
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from pipelines.video_intake.browser import BrowserSession, export_cookies
from pipelines.video_intake.config import IntakeConfig
from pipelines.video_intake.providers.base import (
    CookieExpiredError, RiskControlError, SearchParseError,
)
from pipelines.video_intake.providers.bilibili import (
    BilibiliProvider, parse_bilibili_detail_payload, parse_bilibili_search_payload,
)
from pipelines.video_intake.providers.douyin import DouyinProvider, parse_douyin_search_payload
from pipelines.video_intake.providers.xiaohongshu import (
    XiaohongshuProvider, parse_xhs_search_payload,
)


BILI_RESPONSE = {"code": 0, "data": {"result": [{
    "bvid": "BV1abcd12345", "title": '<em class="keyword">Rainy75</em> &amp; 拆解',
    "duration": "1:02:01", "tag": "机械键盘,试用", "author": "作者",
}]}}


class Parsers(unittest.TestCase):
    def test_bili_search_detail_and_chapters(self):
        [item] = parse_bilibili_search_payload(BILI_RESPONSE)
        self.assertEqual((item.title, item.duration_sec), ("Rainy75 & 拆解", 3721))
        self.assertEqual(item.tags, ["机械键盘", "试用"])
        detail = parse_bilibili_detail_payload({
            "data": {"View": {"desc": "拆解视频"}, "Tags": [{"tag_name": "键盘"}],
                     "view_points": [{"from": 22, "to": 128, "content": "Rainy75"}],
                     "top": {"upper": {"content": {"message": "更正轴体"}}}}
        })
        self.assertEqual(detail["description"], "拆解视频")
        self.assertEqual(detail["tags"], ["键盘"])
        self.assertEqual(detail["chapters"], [{"start_sec": 22, "end_sec": 128, "title": "Rainy75"}])
        self.assertEqual(detail["pinned_comment"], "更正轴体")

    def test_bili_wbi_uses_active_cookies_for_video_search(self):
        api, network = Mock(), Mock()
        api.search.API = {"search": {"web_search_by_type": {"url": "fixture", "method": "GET"}}}
        api.search.SearchObjectType.VIDEO.value = "video"
        api.search.search_by_type = AsyncMock()
        request = network.Api.return_value.update_params.return_value
        type(request).result = property(AsyncMock(return_value=BILI_RESPONSE["data"]))
        with tempfile.TemporaryDirectory() as root, BrowserSession(IntakeConfig(root=root)) as session:
            export_cookies(session.config, "bilibili", [
                dict(domain=".bilibili.com", name="SESSDATA", value="session", httpOnly=True),
                dict(domain=".bilibili.com", name="bili_jct", value="valid", expires=4102444800),
                dict(domain=".bilibili.com", name="buvid3", value="expired", expires=1),
            ])
            with patch.dict(sys.modules, {"bilibili_api": api, "bilibili_api.utils.network": network}):
                result = session.run(BilibiliProvider(session)._wbi("Rainy75", 2, 8))
        api.Credential.from_cookies.assert_called_once_with({"SESSDATA": "session", "bili_jct": "valid"})
        network.Api.assert_called_once_with(url="fixture", method="GET", wbi=True,
                                            credential=api.Credential.from_cookies.return_value)
        network.Api.return_value.update_params.assert_called_once_with(
            keyword="Rainy75", search_type="video", page=2, page_size=8, duration=0)
        api.search.search_by_type.assert_not_called()
        self.assertEqual(result, BILI_RESPONSE["data"])

    def test_bili_wbi_searches_anonymously_without_active_cookies(self):
        with tempfile.TemporaryDirectory() as root, BrowserSession(IntakeConfig(root=root)) as session:
            provider = BilibiliProvider(session)
            for expired in (False, True):
                with self.subTest(expired=expired):
                    if expired:
                        export_cookies(session.config, "bilibili", [
                            dict(domain=".bilibili.com", name="SESSDATA", value="expired", expires=1)])
                    api, network = Mock(), Mock()
                    api.search.search_by_type = AsyncMock(return_value=BILI_RESPONSE["data"])
                    with patch.dict(sys.modules, {"bilibili_api": api, "bilibili_api.utils.network": network}):
                        result = session.run(provider._wbi("Rainy75", 2, 8))
                    api.search.search_by_type.assert_awaited_once_with(
                        keyword="Rainy75", search_type=api.search.SearchObjectType.VIDEO, page=2, page_size=8)
                    network.Api.assert_not_called()
                    self.assertEqual(result, BILI_RESPONSE["data"])

    def test_bili_wbi_fallback_respects_risk(self):
        session = Mock()
        provider = BilibiliProvider(session)
        session.run.side_effect = OSError("上游格式变化")
        session.capture.return_value = BILI_RESPONSE
        with patch.object(provider, "_wbi", Mock()):
            [item] = provider.search("Rainy75")
            self.assertEqual(item.matched_query, "Rainy75")
            session.capture.assert_called_once()
            session.run.side_effect = RuntimeError("412 Precondition Failed")
            with self.assertRaises(RiskControlError):
                provider.search("Rainy75")
            session.capture.assert_called_once()

    def test_bili_exception_text_stops_browser_fallback(self):
        session = Mock()
        session.capture.return_value = BILI_RESPONSE
        provider = BilibiliProvider(session)
        with patch.object(provider, "_wbi", Mock()):
            for message, error in (("captcha required", RiskControlError),
                                   ("请完成安全验证", RiskControlError),
                                   ("login required", CookieExpiredError),
                                   ("账号未登录", CookieExpiredError),
                                   ("HTTP 401 Unauthorized", CookieExpiredError)):
                with self.subTest(message=message):
                    session.run.side_effect = RuntimeError(message)
                    with self.assertRaises(error):
                        provider.search("Rainy75")
                    session.capture.assert_not_called()

    def test_bili_enrich_combines_view_player_and_reply(self):
        api = Mock()
        video = api.video.Video.return_value
        video.get_detail = AsyncMock(return_value={
            "View": {"aid": 42, "cid": 24, "desc": "详情"}, "Tags": [{"tag_name": "拆解"}]})
        video.get_player_info = AsyncMock(return_value={
            "view_points": [{"from": 0, "to": 5, "content": "开场"}]})
        api.comment.get_comments_lazy = AsyncMock(return_value={
            "upper": {"top": {"content": {"message": "更正信息"}}}})
        [item] = parse_bilibili_search_payload(BILI_RESPONSE)
        with tempfile.TemporaryDirectory() as root, BrowserSession(IntakeConfig(root=root)) as session:
            with patch.dict(sys.modules, {"bilibili_api": api}):
                enriched = BilibiliProvider(session).enrich(item)
        video.get_player_info.assert_awaited_once_with(cid=24)
        self.assertEqual(enriched.description, "详情")
        self.assertEqual(enriched.tags, ["拆解"])
        self.assertEqual(enriched.chapters[0]["title"], "开场")
        self.assertEqual(enriched.pinned_comment, "更正信息")

    def test_bili_failed_reply_keeps_chapters_and_reports_error(self):
        api = Mock()
        video = api.video.Video.return_value
        video.get_detail = AsyncMock(return_value={"View": {"aid": 42, "cid": 24, "desc": "详情"}})
        video.get_player_info = AsyncMock(return_value={
            "view_points": [{"from": 0, "to": 5, "content": "Rainy75"}]})
        api.comment.get_comments_lazy = AsyncMock(side_effect=ValueError("评论不可用"))
        [item] = parse_bilibili_search_payload(BILI_RESPONSE)
        with tempfile.TemporaryDirectory() as root, BrowserSession(IntakeConfig(root=root)) as session:
            with patch.dict(sys.modules, {"bilibili_api": api}), self.assertRaises(SearchParseError) as cm:
                BilibiliProvider(session).enrich(item)
        self.assertEqual(cm.exception.partial.chapters[0]["title"], "Rainy75")
        self.assertEqual(cm.exception.partial.description, "详情")

    def test_douyin_video_and_tags(self):
        payload = {"status_code": 0, "data": [{"aweme_info": {
            "aweme_id": "871", "desc": "F75 #狼蛛 #打字音", "author": {"nickname": "作者"},
            "text_extra": [{"hashtag_name": "试听"}],
            "video": {"duration": 12870, "play_addr": {"url_list": ["//cdn.example/video"]}},
        }}]}
        session = Mock()
        session.capture.return_value = payload
        [item] = DouyinProvider(session).search("狼蛛", page=2)
        self.assertEqual(item.duration_sec, 12.87)
        self.assertEqual(item.stream_url, "https://cdn.example/video")
        self.assertEqual(set(item.tags), {"狼蛛", "打字音", "试听"})
        self.assertEqual(item.description, "F75 #狼蛛 #打字音")
        self.assertEqual(item.author, "作者")
        self.assertEqual(item.matched_query, "狼蛛")

    def test_xhs_image_notes_even_with_video_preview_are_rejected(self):
        payload = {"data": {"items": [
            {"id": "im", "note_card": {"type": "normal", "video": {"duration": 10}}},
            {"id": "missing", "note_card": {"display_title": "缺类型"}},
            {"id": "note", "xsec_token": "临时值", "note_card": {
                "type": "video", "display_title": "磁玉轴", "desc": "试打 #磁玉轴[话题]#",
                "tag_list": [{"name": "轴体"}], "user": {"nickname": "作者"},
                "video": {"capa": {"duration": 42},
                          "media": {"stream": {"h264": [{"master_url": "https://cdn.example/v"}]}}},
            }},
        ]}}
        session = Mock()
        session.capture.return_value = payload
        [item] = XiaohongshuProvider(session).search("磁玉轴")
        self.assertEqual(item.source_id, "note")
        self.assertTrue(item.is_video)
        self.assertEqual(item.duration_sec, 42)
        self.assertEqual(item.xsec_token, "临时值")
        self.assertNotIn("临时值", item.url)
        self.assertEqual(item.stream_url, "https://cdn.example/v")
        self.assertEqual(set(item.tags), {"磁玉轴", "轴体"})

    def test_risk_and_cookie_errors(self):
        for payload in ({"code": -352}, {"code": 412}, {"status": 429}, {"data": {"v_voucher": "x"}}):
            with self.assertRaises(RiskControlError):
                parse_bilibili_search_payload(payload)
        for payload in ({"code": 461}, {"status": 471}, {"msg": "请完成滑块验证"}):
            with self.assertRaises(RiskControlError):
                parse_xhs_search_payload(payload)
        with self.assertRaises(RiskControlError):
            parse_douyin_search_payload({"data": [], "nil_info": {"type": "verify_check"}})
        for parse in (parse_bilibili_search_payload, parse_douyin_search_payload, parse_xhs_search_payload):
            with self.assertRaises(CookieExpiredError):
                parse({"status_msg": "请先登录"})

    def test_empty_results_are_distinct_from_schema_changes(self):
        for parse, empty in ((parse_bilibili_search_payload, {"result": []}),
                             (parse_douyin_search_payload, {"data": []}),
                             (parse_xhs_search_payload, {"data": {"items": []}})):
            self.assertEqual(parse(empty), [])
            for payload in (None, {"renamed_list": []}, {"code": 123}):
                with self.assertRaises(SearchParseError):
                    parse(payload)


class BrowserTests(unittest.TestCase):
    @staticmethod
    def _search_page(session, data, platform="douyin", endpoint="/search/item/"):
        page = Mock(url=f"https://www.{platform}.com/search/")
        page.close = AsyncMock()
        page.locator.return_value.first.is_visible = AsyncMock(return_value=False)
        page.get_by_text.return_value.first.is_visible = AsyncMock(return_value=False)

        async def navigate(*args, **kwargs):
            callback = page.on.call_args.args[1]
            for host, kind, status in (("invalid.example", "xhr", 429),
                                       (f"www.{platform}.com", "image", 461),
                                       (f"www.{platform}.com", "fetch", 200)):
                response = Mock(url=f"https://{host}{endpoint}", status=status)
                response.request.resource_type = kind
                response.json = AsyncMock(return_value={"data": data})
                callback(response)
            return Mock(status=200)

        page.goto = navigate
        session._context = AsyncMock()
        session._context.new_page.return_value = page
        session._context.cookies.return_value = []
        return page

    def test_xhs_first_search_survives_client_reload(self):
        with tempfile.TemporaryDirectory() as root, BrowserSession(IntakeConfig(root=root)) as session:
            data = {"items": [{"note_card": {"type": "video"}}]}
            page = self._search_page(session, data, "xiaohongshu", "/search/notes")
            elapsed = 0
            wait_for = asyncio.wait_for

            async def delayed(coro, timeout):
                nonlocal elapsed
                if elapsed < 14:
                    coro.close()
                    elapsed += timeout
                    raise TimeoutError
                return await wait_for(coro, timeout)

            with patch("asyncio.timeout", wraps=asyncio.timeout) as limit, \
                    patch("asyncio.wait_for", new=delayed):
                payload = session.capture("xiaohongshu", page.url, ("/search/notes",))
            limit.assert_any_call(35)
            self.assertEqual(payload["data"], data)

    def test_search_response_can_survive_aborted_navigation_without_another_request(self):
        with tempfile.TemporaryDirectory() as root, BrowserSession(IntakeConfig(root=root)) as session:
            data = {"items": []}
            page = self._search_page(session, data, "xiaohongshu", "/search/notes")
            navigate = page.goto

            async def interrupted(*args, **kwargs):
                await navigate(*args, **kwargs)
                raise RuntimeError("Page.goto: net::ERR_ABORTED")

            page.goto = AsyncMock(side_effect=interrupted)
            self.assertEqual(session.capture("xiaohongshu", page.url, ("/search/notes",)), {"data": data})
            page.goto.assert_awaited_once()

    def test_interrupted_navigation_prioritizes_wall_and_classifies_network_failure(self):
        for path, cause, error in (("/captcha", "ERR_ABORTED", RiskControlError),
                                   ("/login", "ERR_FAILED", CookieExpiredError),
                                   ("/search", "ERR_CONNECTION_RESET", ConnectionError)):
            with self.subTest(path=path), tempfile.TemporaryDirectory() as root, \
                    BrowserSession(IntakeConfig(root=root)) as session:
                page = self._search_page(session, [])
                page.goto = AsyncMock(side_effect=RuntimeError("Page.goto: net::" + cause))
                page.url = "https://www.douyin.com" + path
                with self.assertRaises(error):
                    session.capture("douyin", page.url, ("/search/item/",))
                session._context.cookies.assert_not_awaited()
                page.close.assert_awaited_once()

    def test_xhs_visible_challenge_interrupts_wait_before_response_deadline(self):
        with tempfile.TemporaryDirectory() as root, BrowserSession(IntakeConfig(root=root)) as session:
            page = self._search_page(session, {}, "xiaohongshu", "/search/notes")
            page.locator.return_value.first.is_visible = AsyncMock(return_value=True)

            async def missing(coro, timeout):
                coro.close()
                self.assertLessEqual(timeout, 1)
                raise TimeoutError

            with patch("asyncio.wait_for", new=missing), self.assertRaises(RiskControlError):
                session.capture("xiaohongshu", page.url, ("/search/notes",))
            session._context.cookies.assert_not_awaited()

    def test_visible_wall_stops_even_a_nonempty_search_response(self):
        for marker, error in (("captcha", RiskControlError), ("login", CookieExpiredError)):
            with self.subTest(marker=marker), tempfile.TemporaryDirectory() as root, \
                    BrowserSession(IntakeConfig(root=root)) as session:
                page = self._search_page(session, [{"aweme_id": "1"}])

                def visible(selector):
                    locator = Mock()
                    locator.first.is_visible = AsyncMock(return_value=marker in selector)
                    return locator

                page.locator.side_effect = visible
                with self.assertRaises(error):
                    session.capture("douyin", page.url, ("/search/item/",))
                session._context.cookies.assert_not_awaited()
                page.close.assert_awaited_once()

    def test_ordinary_login_hint_is_not_a_wall(self):
        with tempfile.TemporaryDirectory() as root, BrowserSession(IntakeConfig(root=root)) as session:
            page = self._search_page(session, [])

            def hint(text, *, exact):
                locator = Mock()
                locator.first.is_visible = AsyncMock(return_value=text == "登录后" and not exact)
                return locator

            page.get_by_text.side_effect = hint
            self.assertEqual(session.capture("douyin", page.url, ("/search/item/",)), {"data": []})

    def test_search_does_not_replace_export_with_incomplete_snapshot(self):
        with tempfile.TemporaryDirectory() as root, BrowserSession(IntakeConfig(root=root)) as session:
            page = self._search_page(session, [{"aweme_id": "1"}])
            entries = [dict(domain=".douyin.com", path="/", name=name, value="fixture")
                       for name in ("sessionid", "other")]
            export_cookies(session.config, "douyin", entries)
            target = session.config.cookie_file("douyin")
            before = target.read_bytes()
            for partial in ([], entries[1:], entries[:1], [dict(entries[0], value=""), entries[1]],
                            [dict(entries[0], expires=1), entries[1]]):
                with self.subTest(count=len(partial)):
                    session._context.cookies.return_value = partial
                    session.capture("douyin", page.url, ("/search/item/",))
                    self.assertEqual(target.read_bytes(), before)

    def test_search_refreshes_only_a_complete_login_snapshot(self):
        with tempfile.TemporaryDirectory() as root, BrowserSession(IntakeConfig(root=root)) as session:
            page = self._search_page(session, [{"aweme_id": "1"}])
            target = session.config.cookie_file("douyin")
            entry = dict(domain=".douyin.com", path="/", name="other", value="fixture")
            session._context.cookies.return_value = [entry]
            session.capture("douyin", page.url, ("/search/item/",))
            self.assertFalse(target.exists())
            export_cookies(session.config, "douyin", [entry])
            before = target.read_bytes()
            session._context.cookies.return_value = [entry, dict(entry, name="sessionid")]
            session.capture("douyin", page.url, ("/search/item/",))
            self.assertNotEqual(target.read_bytes(), before)

    def test_netscape_cookie_isolation_and_lazy_session(self):
        with tempfile.TemporaryDirectory() as root:
            cfg = IntakeConfig(root=Path(root))
            with BrowserSession(cfg):
                self.assertFalse(cfg.profile_dir.exists())
            rows = [dict(domain=domain, path="/", name="id", value=str(i), httpOnly=True,
                         expires=-1, secure=True)
                    for i, domain in enumerate([".douyin.com", ".notdouyin.com", ".bilibili.com"])]
            export_cookies(cfg, "douyin", rows)
            jar = http.cookiejar.MozillaCookieJar(str(cfg.cookie_file("douyin")))
            jar.load(ignore_discard=True, ignore_expires=True)
            self.assertEqual([(c.domain, c.value) for c in jar], [(".douyin.com", "0")])

    def test_interception_filters_wrong_origin_and_non_xhr(self):
        with tempfile.TemporaryDirectory() as root, BrowserSession(IntakeConfig(root=root)) as session:
            page = self._search_page(session, [])
            payload = session.capture("douyin", "https://www.douyin.com/", ("/search/item/",))
            self.assertEqual(payload, {"data": []})
            page.close.assert_awaited_once()
            page.url = "https://www.douyin.com/login"
            with self.assertRaises(CookieExpiredError):
                session.capture("douyin", "https://www.douyin.com/", ("/search/item/",))
            page.url = "https://www.douyin.com/captcha"
            with self.assertRaises(RiskControlError):
                session.capture("douyin", "https://www.douyin.com/", ("/search/item/",))
