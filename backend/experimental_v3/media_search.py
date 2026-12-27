"""仅供离线 search-fetch 主动调用。服务凭证不进入清单或日志。"""

import json
import os
import re
import time
from dataclasses import dataclass
from html import unescape
from html.parser import HTMLParser
from threading import Lock
from urllib.parse import unquote, urlencode

import httpx

from .media_download import MAX_PAGE_BYTES, _Downloader, public_host
from .media_manifest import DEFAULT_COLOR
from .media_match import CJK, VARIANT, brand_names, color_in, normalized, token_pattern


@dataclass(frozen=True)
class SearchHit:
    url: str
    title: str = ""
    source_page_url: str = ""
    domain: str = ""
    width: int = 0
    height: int = 0


def build_search_queries(brand, model_name, color_key=DEFAULT_COLOR):
    english, chinese = brand_names(brand)
    color = "" if color_key == DEFAULT_COLOR else " " + color_key
    queries = [f"{english} {model_name} mechanical keyboard top view white background{color}"]
    if CJK.search(brand + model_name):
        queries.append(f"{chinese} {model_name} 机械键盘 正面 俯拍 白底 官图{color}")
    queries.append(f"{english} {model_name} mechanical keyboard product photo{color}")
    return [" ".join(query.split()) for query in queries]


class _BingImages(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        values = dict(attrs)
        raw = values.get("m") or values.get("data-m")
        if not raw or ("iusc" not in (values.get("class") or "").split() and "murl" not in raw):
            return
        try:
            self.rows.append(json.loads(raw if '"' in raw else unescape(raw)))
        except (ValueError, RecursionError):
            pass


def _fields(provider, row):
    if provider == "public":
        return (row.get("murl"), row.get("t"), row.get("purl"), row.get("w"), row.get("h"))
    if provider == "serper":
        return (row.get("imageUrl"), row.get("title"), row.get("link"), row.get("imageWidth"), row.get("imageHeight"))
    if provider == "serpapi":
        return (row.get("original"), row.get("title"), row.get("link"), row.get("original_width"),
                row.get("original_height"))
    if provider == "tavily":
        return (row.get("url"), row.get("description"), row.get("source_url"), row.get("width"), row.get("height"))
    if provider == "bing":
        return (row.get("contentUrl"), row.get("name"), row.get("hostPageUrl"), row.get("width"), row.get("height"))
    props = row.get("properties")
    if isinstance(props, dict):
        return (props.get("url"), row.get("title"), row.get("url"), props.get("width"), props.get("height"))


def _parse(provider, data, limit):
    if provider == "public":
        parser = _BingImages()
        parser.feed(data.decode("utf-8", "replace"))
        parser.close()
        rows = parser.rows
    else:
        payload = json.loads(data)
        field = {"serper": "images", "serpapi": "images_results", "tavily": "images",
                 "bing": "value", "brave": "results"}[provider]
        rows = payload.get(field) if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []

    def dimension(value):
        return int(value) if re.fullmatch(r"[0-9]{1,7}", str(value)) else 0

    results = {}
    for row in rows:
        if provider == "tavily" and isinstance(row, str):
            row = {"url": row}
        if not isinstance(row, dict) or not (values := _fields(provider, row)):
            continue
        url, title, page, width, height = values
        domain = public_host(url)
        if not domain or url in results or (page and not public_host(page)):
            continue
        results[url] = SearchHit(url, title if isinstance(title, str) else "", page or "", domain,
                                 dimension(width), dimension(height))
        if len(results) >= limit:
            break
    return list(results.values())


class _SerpApiTransport(httpx.BaseTransport):
    """仅在传输层的独立请求上补查询参数，httpx 的请求日志看不到密钥。"""

    def __init__(self, key, transport):
        self.key = key
        self.inner = transport or httpx.HTTPTransport(trust_env=False)

    def handle_request(self, request):
        url = request.url.copy_add_param("api_key", self.key)
        return self.inner.handle_request(httpx.Request("GET", url, headers=request.headers,
                                                        extensions=request.extensions))

    def close(self):
        self.inner.close()


_rate_lock = Lock()
_last_request = 0.0


def _throttle(seconds):
    global _last_request
    with _rate_lock:
        delay = _last_request + max(1.5, seconds) - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        _last_request = time.monotonic()


def _request(provider, query, limit, key):
    if provider == "public":
        params = urlencode(dict(q=query, form="HDRSC3", first=1))
        return "https://www.bing.com/images/search?" + params, {}
    if not key:
        raise ValueError("请设置图片搜索服务密钥或指定 public")
    if provider == "serper":
        return "https://google.serper.dev/images", dict(
            method="POST", headers={"X-API-KEY": key}, json={"q": query, "num": limit})
    if provider == "serpapi":
        return "https://serpapi.com/search.json", dict(params={"engine": "google_images", "q": query, "num": limit})
    if provider == "tavily":
        return "https://api.tavily.com/search", dict(
            method="POST", headers={"Authorization": "Bearer " + key},
            json=dict(query=query, include_images=True, include_image_descriptions=True, max_results=min(limit, 20)))
    params = {"q": query, "count": limit}
    if provider == "bing":
        return "https://api.bing.microsoft.com/v7.0/images/search", dict(
            params=params, headers={"Ocp-Apim-Subscription-Key": key})
    if provider == "brave":
        return "https://api.search.brave.com/res/v1/images/search", dict(
            params=params, headers={"X-Subscription-Token": key})
    raise ValueError("不支持的图片搜索服务")


def provider_name(provider):
    return (provider or os.getenv("KEYMIND_IMAGE_SEARCH_PROVIDER")
            or ("serper" if os.getenv("KEYMIND_IMAGE_SEARCH_API_KEY", "").strip() else "public"))


def search_images(query, *, limit=10, provider=None, transport=None, rate_limit_sec=1.5):
    if limit <= 0:
        return []
    key = os.getenv("KEYMIND_IMAGE_SEARCH_API_KEY", "").strip()
    provider = provider_name(provider)
    url, options = _request(provider, query, limit, key)
    offline = isinstance(transport, httpx.MockTransport)
    if provider == "serpapi":
        transport = _SerpApiTransport(key, transport)
    with httpx.Client(transport=transport, trust_env=False, timeout=httpx.Timeout(12, connect=5),
                      headers={"User-Agent": "KeyMind/1.0"}) as client:
        result = _Downloader(client, offline).read(
            url, MAX_PAGE_BYTES, api=provider != "public",
            before_request=lambda: _throttle(rate_limit_sec), **options)
    if not result:
        return []
    try:
        return _parse(provider, result[0], limit)
    except (ValueError, AssertionError, RecursionError):
        return []


_BLOCKED = re.compile(r"shutterstock|istockphoto|gettyimages|alamy|dreamstime|123rf|depositphotos|vecteezy|"
                      r"goofish|xianyu|mercari|ebay|karousell|carousell|^post\.smzdm\.com$")
_TRUSTED = (
    "cdn.shopify.com", "rtings.com", "wobkey.com", "vgnlab.com", "atk.store", "aulagear.com",
    "aulagaming.com", "mchose.store", "epomaker.com", "qwertykeys.com", "kbdfans.com", "drunkdeer.com",
    "mechkeys.com", "whatgeek.com", "keychron.com", "nuphy.com", "kprepublic.com", "keebmonkey.com",
    "monsgeek.com", "akkogear.com", "jd.com", "360buyimg.com", "vgnclub.com", "vgnlab.com.cn",
)
_NOISE = re.compile(r"watermark|manuals?\b|mouse combo|wallpaper|replacement|keycaps? only|"
                    r"说明书|拆解|键鼠套装|水印|参数表|仅外壳|定位板|轴下垫|夹心棉|键帽套装|键盘前瞻|多款对比")
_SIBLING = re.compile(r"(?<![a-z0-9])(?:mad[-_ ]?\d{2}(?:pro|he)|"
                      r"(?:(?:[afg]|ak|mad|qk|odin|tofu|taco)[-_ ]?\d{2,3}[a-z]?|odin[\W_]*v\d+)(?![a-z0-9]))")


def trusted_source(hit):
    hosts = (public_host(hit.url), public_host(hit.source_page_url), hit.domain)
    return any(host == domain or host.endswith("." + domain) for host in hosts if host for domain in _TRUSTED) or any(
        re.search(r"(?:^|\.)(?:madlions\w*|amazon|media-amazon)\.", host) for host in hosts if host)


def _score(hit, model_name, brand, color_key, colors):
    hosts = [public_host(hit.url), public_host(hit.source_page_url) if hit.source_page_url else None,
             hit.domain.lower()]
    if not hosts[0] or any(_BLOCKED.search(host) for host in hosts if host):
        return None
    if (0 < hit.width < 320 or 0 < hit.height < 180 or
            (hit.width and hit.height and not 0.5 <= hit.width / hit.height <= 3.5)):
        return None
    title = normalized(hit.title)
    fields = [title, normalized(unquote(hit.url)), normalized(unquote(hit.source_page_url))]
    if _NOISE.search(title):
        return None
    if color_key != DEFAULT_COLOR:
        # 搜索词含配色不等于结果同色，避免让白底或其他版本冒充配色实拍。
        labels = re.sub(r"white[\W_]*background|白底|白色背景", "", " ".join(fields))
        if color_in(labels, colors or {color_key}) != color_key:
            return None
    # 型号各部分须在同一处连续出现，禁止用标题的 F75 和域名中的 Pro 拼出型号。
    patterns = [token_pattern(prefix + " " + name) for name in model_name.split("/")
                for prefix in {"", *brand_names(brand)}]
    scores = []
    for text, weight in zip(fields, (60, 32, 40)):
        matches = [m for pattern in patterns for m in pattern.finditer(text)]
        if any(VARIANT.match(text, m.end()) for m in matches):
            return None
        for other in _SIBLING.finditer(text):
            if any(m.start() <= other.start() and other.end() <= m.end() for m in matches):
                continue
            same_base = token_pattern(other[0]).search(normalized(model_name))
            if text == title or VARIANT.match(text, other.end()) or not same_base:
                return None
        if matches:
            scores.append(weight)
    if not scores:
        return None
    branded = any(name and normalized(name) in title for name in brand_names(brand))
    return sum(scores) + 25 * trusted_source(hit) + 15 * branded + min(hit.width, 1600) / 200


def rank_hits(hits, model_name, brand="", color_key=DEFAULT_COLOR, colors=None):
    ranked = [(score, hit) for hit in hits if (score := _score(hit, model_name, brand, color_key, colors)) is not None]
    return [hit for _, hit in sorted(ranked, key=lambda pair: -pair[0])]
