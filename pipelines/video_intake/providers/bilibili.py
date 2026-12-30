"""B 站 WBI 搜索和网页搜索响应，详情以首 P 的章节为准。"""
import asyncio
from dataclasses import replace
from html import unescape
from http.cookiejar import MozillaCookieJar
import re
from time import time
from urllib.parse import urlencode

from ..schemas import Candidate
from .base import CookieExpiredError, RiskControlError, SearchParseError, check_payload, check_status, rows


def _clean(text):
    return unescape(re.sub(r"<[^>]+>", "", text or "")).strip()


def _seconds(value):
    seconds = 0
    for part in str(value or 0).split(":"):
        seconds = seconds * 60 + float(part)
    return seconds


def _tags(value):
    if isinstance(value, str):
        value = value.split(",")
    tags = [_clean(t.get("tag_name") if isinstance(t, dict) else t) for t in value or []]
    return list(dict.fromkeys(t for t in tags if t))


def parse_bilibili_search_payload(payload) -> list[Candidate]:
    check_payload(payload)
    data = payload.get("data", payload)
    if not isinstance(data, dict):
        raise SearchParseError("B 站搜索结构变化")
    items = rows(data.get("result"))
    if any("result_type" in row for row in items):
        items = [item for group in items if group.get("result_type") == "video"
                 for item in rows(group.get("data"))]
    results = []
    for row in items:
        if row.get("type", "video") != "video":
            continue
        try:
            bvid = row["bvid"]
            results.append(Candidate(
                "bilibili", bvid, f"https://www.bilibili.com/video/{bvid}?p=1",
                _clean(row["title"]), author=_clean(row.get("author")),
                description=_clean(row.get("description")), tags=_tags(row.get("tag")),
                duration_sec=_seconds(row.get("duration")),
            ))
        except (KeyError, ValueError, TypeError):
            continue
    if items and not results:
        raise SearchParseError("B 站搜索结果缺少有效视频字段")
    return results


def _pinned_comment(reply):
    top = reply.get("top") or {}
    upper = reply.get("upper") or {}
    for item in (top.get("upper"), upper.get("top"), top, reply.get("pinned_comment")):
        if isinstance(item, str):
            return item
        if isinstance(item, dict):
            message = (item.get("content") or {}).get("message")
            if message:
                return message
    return ""


def parse_bilibili_detail_payload(payload) -> dict:
    """接受详情、播放器 view_points 与评论区置顶合并后的数据，兼容带 data 的外壳。"""
    check_payload(payload)
    data = payload.get("data", payload)
    if not isinstance(data, dict):
        raise SearchParseError("B 站详情结构变化")
    view = data.get("View", data)
    chapters = []
    try:
        for point in rows(data.get("view_points") or view.get("view_points") or []):
            start, end = float(point["from"]), float(point["to"])
            if 0 <= start < end < float("inf"):
                chapters.append({"start_sec": start, "end_sec": end,
                                 "title": _clean(point.get("content") or point.get("title"))})
        return {
            "description": _clean(view.get("desc")),
            "tags": _tags(data.get("Tags") or data.get("tags") or data.get("tag")),
            "chapters": chapters,
            "pinned_comment": _pinned_comment(data.get("Reply") or data.get("reply") or data),
        }
    except (AttributeError, KeyError, ValueError, TypeError):
        raise SearchParseError("B 站详情字段变化") from None


def _check_exception(exc):
    for attr in ("code", "status", "status_code"):
        check_status(getattr(exc, attr, None))
    # 客户端可能只在异常文本中给出平台消息，不能按一般接口错误切换到网页。
    message = str(exc)
    if re.search(r"v_voucher|(?<!\d)(?:412|429|-352)(?!\d)", message):
        raise RiskControlError("B 站要求验证") from None
    check_payload({"message": message})
    if re.search(r"\bHTTP(?:/\d(?:\.\d)?)?(?: Error)?\s+401\b|(?<!\d)-10[01](?!\d)", message, re.I):
        raise CookieExpiredError("B 站登录失效") from None


class BilibiliProvider:
    platform = "bilibili"

    def __init__(self, session):
        self.session = session

    def _credential(self):
        from bilibili_api import Credential

        path = self.session.config.cookie_file(self.platform)
        cookies = {}
        if path.exists():
            jar = MozillaCookieJar(str(path))
            jar.load(ignore_expires=True, ignore_discard=True)
            cookies = {c.name: c.value for c in jar if not c.expires or c.expires > time()}
        return cookies, Credential.from_cookies(cookies)

    async def _wbi(self, query, page, limit):
        from bilibili_api import search

        cookies, credential = self._credential()
        if cookies:
            from bilibili_api.utils.network import Api

            api = Api(**search.API["search"]["web_search_by_type"], credential=credential, wbi=True)
            request = api.update_params(keyword=query, search_type=search.SearchObjectType.VIDEO.value,
                                        page=page, page_size=limit, duration=0).result
        else:
            request = search.search_by_type(keyword=query, search_type=search.SearchObjectType.VIDEO,
                                            page=page, page_size=limit)
        return await asyncio.wait_for(request, timeout=25)

    def search(self, query: str, page=1, limit=20) -> list[Candidate]:
        try:
            candidates = parse_bilibili_search_payload(self.session.run(self._wbi(query, page, limit)))
        except (RiskControlError, CookieExpiredError):
            raise
        except Exception as exc:
            # 上游客户端与页面结构可能独立变化。明确风控时不再改走浏览器。
            _check_exception(exc)
            url = "https://search.bilibili.com/video?" + urlencode({"keyword": query, "page": page})
            payload = self.session.capture(self.platform, url, ("/search/type", "/search/all/v2"))
            candidates = parse_bilibili_search_payload(payload)
        return [replace(item, matched_query=query) for item in candidates[:limit]]

    async def _detail(self, candidate):
        from bilibili_api import comment, video

        _, credential = self._credential()
        video_obj = video.Video(bvid=candidate.source_id, credential=credential)
        data = await video_obj.get_detail()
        check_payload(data)
        view = data["View"]
        missing = []
        for field in ("view_points", "Reply"):
            try:
                if field == "view_points":
                    player = await video_obj.get_player_info(cid=view["cid"])
                    check_payload(player)
                    data[field] = player.get(field)
                elif not _pinned_comment(data.get(field) or {}):
                    reply = await comment.get_comments_lazy(
                        oid=view["aid"], type_=comment.CommentResourceType.VIDEO, credential=credential)
                    check_payload(reply)
                    data[field] = reply
            except (RiskControlError, CookieExpiredError):
                raise
            except Exception as exc:
                _check_exception(exc)
                missing.append(field)
        detail = parse_bilibili_detail_payload(data)
        enriched = replace(candidate, **{k: v for k, v in detail.items() if v})
        if missing:
            raise SearchParseError("B 站可选字段读取失败 " + ", ".join(missing), partial=enriched)
        return enriched

    def enrich(self, candidate: Candidate) -> Candidate:
        try:
            return self.session.run(asyncio.wait_for(self._detail(candidate), timeout=45))
        except (RiskControlError, CookieExpiredError, SearchParseError, TimeoutError):
            raise
        except Exception as exc:
            _check_exception(exc)
            raise SearchParseError("B 站详情读取失败") from exc
