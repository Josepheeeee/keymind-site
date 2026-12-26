"""用离线响应样本核对三平台结构、异常分类和浏览器隔离。"""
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
            page = Mock(url="https://www.douyin.com/search/")
            page.close = AsyncMock()
            page.locator.return_value.first.is_visible = AsyncMock(return_value=False)
            page.get_by_text.return_value.first.is_visible = AsyncMock(return_value=False)

            async def navigate(*args, **kwargs):
                callback = page.on.call_args.args[1]
                for host, kind, status in (("invalid.example", "xhr", 429),
                                           ("www.douyin.com", "image", 461),
                                           ("www.douyin.com", "fetch", 200)):
                    response = Mock(url=f"https://{host}/search/item/", status=status)
                    response.request.resource_type = kind
                    response.json = AsyncMock(return_value={"data": []})
                    callback(response)
                return Mock(status=200)

            page.goto = navigate
            session._context = AsyncMock()
            session._context.new_page.return_value = page
            session._context.cookies.return_value = []
            payload = session.capture("douyin", "https://www.douyin.com/", ("/search/item/",))
            self.assertEqual(payload, {"data": []})
            page.close.assert_awaited_once()
            page.url = "https://www.douyin.com/login"
            with self.assertRaises(CookieExpiredError):
                session.capture("douyin", "https://www.douyin.com/", ("/search/item/",))
            page.url = "https://www.douyin.com/captcha"
            with self.assertRaises(RiskControlError):
                session.capture("douyin", "https://www.douyin.com/", ("/search/item/",))
