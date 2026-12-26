"""搜源协议和通用响应校验。"""
import re
from typing import Protocol
from urllib.parse import urlsplit

from ..schemas import Candidate


class SearchProvider(Protocol):
    platform: str

    def search(self, query: str, page: int = 1, limit: int = 20) -> list[Candidate]: ...

    def enrich(self, candidate: Candidate) -> Candidate: ...


class RiskControlError(RuntimeError):
    """平台要求人机验证或已限流。"""


class CookieExpiredError(RuntimeError):
    """需重新登录，批处理不进入交互流程。"""


class SearchParseError(RuntimeError):
    """响应不符合搜源契约，不能误判为零命中。"""

    def __init__(self, message, *, partial=None):
        super().__init__(message)
        self.partial = partial


def check_status(status):
    if str(status) in ("412", "-412", "429", "461", "471", "-352"):
        raise RiskControlError("平台风控或限流")
    if str(status) in ("401", "-101", "-100"):
        raise CookieExpiredError("平台登录失效")


def check_payload(payload):
    if not isinstance(payload, dict):
        raise SearchParseError("接口未返回对象")
    data = payload.get("data")
    for obj in (payload, data, payload.get("nil_info"), payload.get("search_nil_info")):
        if not isinstance(obj, dict):
            continue
        message = " ".join(str(obj.get(k, "")) for k in ("message", "msg", "status_msg", "type"))
        if (any(obj.get(k) for k in ("v_voucher", "captcha", "verify_url", "verify_check"))
                or re.search(r"captcha|verify_check|滑块|验证码|安全验证|访问频繁|风控", message, re.I)):
            raise RiskControlError("平台要求验证")
        if (obj.get("need_login") or obj.get("login_required")
                or re.search(r"登录|登陆|login required|not logged in", message, re.I)):
            raise CookieExpiredError("平台要求登录")
    for key in ("http_status", "code", "status_code", "status"):
        code = payload.get(key)
        check_status(code)
        if code is not None and str(code) not in ("0", "200", "ok", "success"):
            raise SearchParseError("平台返回异常状态")
    if payload.get("success") is False:
        raise SearchParseError("请求未成功")


def rows(value):
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise SearchParseError("结果列表格式变化")
    return value


def hashtags(description, tags, name):
    labels = [t.get(name, "") if isinstance(t, dict) else t for t in tags or []]
    labels.extend(re.findall(r"#([^\s#\[\]，。！？]+)", description))
    return list(dict.fromkeys(x for x in labels if isinstance(x, str) and x))


def stream_url(urls):
    for url in urls:
        if not isinstance(url, str):
            continue
        if url.startswith("//"):
            url = "https:" + url
        parts = urlsplit(url)
        if parts.scheme in ("http", "https") and parts.hostname and not parts.username:
            return parts._replace(scheme="https").geturl()
    return ""
