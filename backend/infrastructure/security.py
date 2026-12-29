"""供装配层选用的生产检查、请求边界与不可信文本隔离。"""

import os
import re
import time
from collections.abc import Mapping
from html import escape
from ipaddress import ip_address, ip_network

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import Response
from starlette.types import ASGIApp

from backend.domain.ports import InMemoryRateLimiter


def fence_untrusted_text(tag: str, text: str) -> str:
    """标签由调用方选择，正文中的同名闭合标签也只能作为文本。"""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", tag):
        raise ValueError("不可信文本标签无效")
    name = "untrusted_" + tag.removeprefix("untrusted_")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "\ufffd", text)
    return f"<{name}>{escape(text, quote=False)}</{name}>"


def tier_config() -> dict[str, tuple[int, float]]:
    return {
        "read": (120, 60.0),
        "preview": (60, 60.0),
        "voice": (20, 60.0),
        "agent": (12, 60.0),
    }


class TieredRateLimiter(InMemoryRateLimiter):
    def __init__(self, tiers=None, *, clock=time.monotonic):
        super().__init__({**tier_config(), **(tiers or {})}, clock=clock)


def client_key(request, trusted_proxies=()) -> str:
    """只从可信直连代理开始向左剥离已知代理，拒绝采信客户端自填的前缀。"""
    peer = request.client.host if request.client else "unknown"
    if not trusted_proxies:
        return peer
    if isinstance(trusted_proxies, str):
        trusted_proxies = trusted_proxies.split(",")
    networks = [ip_network(value.strip(), strict=False) for value in trusted_proxies]
    try:
        address = ip_address(peer)
        headers = Headers(request.headers)
        chain = headers.getlist("x-forwarded-for") or headers.getlist("x-real-ip")
        for hop in reversed(",".join(chain).split(",")):
            if not any(address in network for network in networks):
                break
            address = ip_address(hop.strip())
        return str(address)
    except ValueError:
        return peer


def _allowed_hosts(env):
    return {
        host.strip().lower()
        for host in env.get("KEYMIND_ALLOWED_HOSTS", "").split(",")
        if host.strip()
    }


def assert_production_ready(features: dict, env: Mapping[str, str]) -> None:
    if env.get("KEYMIND_ENV") != "production":
        return
    if env.get("KEYMIND_VOICE_LOG") != "0" or features.get("voiceLog"):
        raise RuntimeError("生产环境必须设置 KEYMIND_VOICE_LOG=0 并关闭录音留存")
    if env.get("KEYMIND_MEDIA_REVIEW") == "1" or features.get("mediaReview"):
        raise RuntimeError("生产环境禁止启用 KEYMIND_MEDIA_REVIEW")
    if features.get("simulatedCatalog"):
        raise RuntimeError("生产环境禁止启用 simulatedCatalog")
    hosts = _allowed_hosts(env)
    if not hosts or "*" in hosts:
        raise RuntimeError("生产环境必须显式设置 KEYMIND_ALLOWED_HOSTS")


class SecurityHeaders:
    @staticmethod
    def as_dict() -> dict[str, str]:
        return {
            "Content-Security-Policy": (
                "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; "
                "object-src 'none'; frame-ancestors 'none'; "
                "base-uri 'self'; form-action 'self'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data: blob:; media-src 'self' blob:; worker-src 'self' blob:"
            ),
            "Referrer-Policy": "no-referrer",
            "Permissions-Policy": "microphone=(self)",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
        }


def _trusted_host(host: str, env: Mapping[str, str]) -> bool:
    # 只接受明确列出的主机。拒绝用户信息、路径、多个 Host 和无效端口。
    match = re.fullmatch(r"([a-z0-9.-]+|\[[a-f0-9:]+\])(?::([0-9]{1,5}))?", host)
    if not match or (match[2] and not 1 <= int(match[2]) <= 65535):
        return False
    return bool({host, match[1]} & _allowed_hosts(env))


def validate_request(
    headers: Mapping[str, str], *, method="GET", scheme="https", env=None
) -> bool:
    """生产写请求与 WebSocket 要求同源。开发模式保留无 Origin 的本地调用。"""
    env = os.environ if env is None else env
    strict = env.get("KEYMIND_ENV") == "production"
    fields = {}
    for key, value in headers.items():
        key = key.lower()
        if key in ("host", "origin", "sec-fetch-site"):
            if key in fields:
                return False
            fields[key] = value.lower()
    host, origin = fields.get("host", ""), fields.get("origin")
    safe = method.upper() in ("GET", "HEAD", "OPTIONS")
    if not strict:
        return safe or origin in (None, f"http://{host}", f"https://{host}")
    if not _trusted_host(host, env):
        return False
    site = fields.get("sec-fetch-site")
    if site is not None and site != "same-origin" and not (safe and site == "none"):
        return False
    if origin is None:
        return safe
    protocol = {"wss": "https", "ws": "http"}.get(scheme, scheme)
    return origin == f"{protocol}://{host}"


def build_security_middleware(app: ASGIApp, *, env=None) -> ASGIApp:
    """纯 ASGI 包装，不缓冲 SSE。由部署层在可信代理后传入实际 scheme。"""
    headers = SecurityHeaders.as_dict()

    async def middleware(scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await app(scope, receive, send)

        async def secure_send(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).update(headers)
            await send(message)

        if not validate_request(
            Headers(scope=scope),
            method=scope.get("method", "WEBSOCKET"),
            scheme=scope["scheme"],
            env=env,
        ):
            if scope["type"] == "websocket":
                return await send({"type": "websocket.close", "code": 1008})
            return await Response(status_code=403)(scope, receive, secure_send)
        await app(scope, receive, secure_send)

    return middleware
