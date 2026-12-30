"""抖音网页视频搜索的 XHR 响应。"""
from dataclasses import replace
from urllib.parse import quote

from ..schemas import Candidate
from .base import SearchParseError, check_payload, hashtags, rows, stream_url


def parse_douyin_search_payload(payload) -> list[Candidate]:
    check_payload(payload)
    data = payload.get("data", payload)
    items = rows(data.get("aweme_list") if isinstance(data, dict) else data)
    results = []
    images = 0
    for item in items:
        info = item.get("aweme_info") or item
        if not isinstance(info, dict):
            continue
        if info.get("images"):
            images += 1
            continue
        try:
            video = info.get("video") or {}
            if not video and not info.get("duration"):
                continue
            source_id = str(info.get("aweme_id") or "")
            desc = info.get("desc") or ""
            play = video.get("play_addr") or {}
            results.append(Candidate(
                "douyin", source_id, f"https://www.douyin.com/video/{source_id}",
                info.get("item_title") or info.get("title") or desc,
                author=(info.get("author") or {}).get("nickname") or "",
                duration_sec=float(video.get("duration") or info.get("duration") or 0) / 1000,
                description=desc, tags=hashtags(desc, info.get("text_extra"), "hashtag_name"),
                stream_url=stream_url(play.get("url_list") or []),
            ))
        except (ValueError, TypeError, AttributeError):
            continue
    if len(items) > images and not results:
        raise SearchParseError("抖音搜索结果缺少有效视频字段")
    return results


class DouyinProvider:
    platform = "douyin"
    enrich_is_local = True

    def __init__(self, session):
        self.session = session

    def search(self, query: str, page=1, limit=20) -> list[Candidate]:
        payload = self.session.capture(
            self.platform, f"https://www.douyin.com/search/{quote(query, safe='')}?type=video",
            ("/search/item/", "/general/search/single/"), page=page,
        )
        return [replace(c, matched_query=query) for c in parse_douyin_search_payload(payload)[:limit]]

    def enrich(self, candidate: Candidate) -> Candidate:
        # 视频卡本身包含描述、标签与可选播放流。
        return candidate
