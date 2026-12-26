"""小红书 search/notes 响应。图文笔记即便附带预览动图也不能进入视频库。"""
from dataclasses import replace
from urllib.parse import urlencode

from ..schemas import Candidate
from .base import SearchParseError, check_payload, hashtags, rows, stream_url


def _streams(video):
    yield video.get("url")
    streams = ((video.get("media") or {}).get("stream") or {})
    for formats in streams.values():
        for item in formats:
            yield item.get("master_url")
            yield from item.get("backup_urls") or []


def parse_xhs_search_payload(payload) -> list[Candidate]:
    check_payload(payload)
    data = payload.get("data", payload)
    if not isinstance(data, dict):
        raise SearchParseError("小红书搜索结构变化")
    results = []
    video_count = 0
    for item in rows(data.get("items")):
        card = item.get("note_card") or item
        if not isinstance(card, dict) or card.get("type") != "video":
            continue
        video_count += 1
        try:
            source_id = item.get("id") or card.get("note_id") or ""
            desc = card.get("desc") or ""
            user = card.get("user") or {}
            video = card.get("video") or {}
            duration = (video.get("capa") or {}).get("duration") or video.get("duration")
            results.append(Candidate(
                "xiaohongshu", source_id, f"https://www.xiaohongshu.com/explore/{source_id}",
                card.get("display_title") or card.get("title") or desc,
                author=user.get("nickname") or user.get("nick_name") or "",
                duration_sec=float(duration or 0), description=desc,
                tags=hashtags(desc, card.get("tag_list"), "name"),
                xsec_token=item.get("xsec_token") or card.get("xsec_token") or "",
                stream_url=stream_url(_streams(video)),
            ))
        except (ValueError, TypeError, AttributeError):
            continue
    if video_count and not results:
        raise SearchParseError("小红书视频字段变化")
    return results


class XiaohongshuProvider:
    platform = "xiaohongshu"
    enrich_is_local = True

    def __init__(self, session):
        self.session = session

    def search(self, query: str, page=1, limit=20) -> list[Candidate]:
        url = "https://www.xiaohongshu.com/search_result?" + urlencode(
            {"keyword": query, "source": "web_search_result_notes"})
        payload = self.session.capture(self.platform, url, ("/search/notes",), page=page)
        return [replace(c, matched_query=query) for c in parse_xhs_search_payload(payload)[:limit]]

    def enrich(self, candidate: Candidate) -> Candidate:
        # 搜索响应缺少直链时，下载器仍可用笔记页和临时 xsec_token。
        return candidate
