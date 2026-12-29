"""HTTP 安全头、分级限流、请求追踪与缓存策略的统一薄中间件。"""

import os
import uuid

from fastapi import Request
from fastapi.responses import JSONResponse

from backend.domain.ports import RateLimiter
from backend.infrastructure.security import (
    SecurityHeaders,
    TieredRateLimiter,
    client_key,
    validate_request,
)
from backend.presentation.cache_headers import cache_control_for


def _rate_tier(path: str) -> str:
    if path.startswith("/api/v1/ag-ui/run"):
        return "agent"
    if path.startswith("/api/v1/voice/"):
        return "voice"
    if path.startswith("/api/v1/catalog/preview"):
        return "preview"
    return "read"


def install_http_middleware(
    app,
    *,
    media_review_dir=None,
    rate_limiter: RateLimiter | None = None,
    trusted_proxies=(),
):
    limiter = rate_limiter if rate_limiter is not None else TieredRateLimiter()
    sec_headers = SecurityHeaders.as_dict()
    proxies = trusted_proxies or os.getenv("KEYMIND_TRUSTED_PROXIES", "")

    @app.middleware("http")
    async def guard_and_headers(request: Request, call_next):
        req_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        path = request.scope["path"]
        response = None

        if not validate_request(
            request.headers,
            method=request.method,
            scheme=request.url.scheme,
        ):
            response = JSONResponse({}, 403)
        elif request.method == "POST":
            if media_review_dir is None and path.startswith("/api/v1/local/media-review/"):
                response = JSONResponse({}, 404)
            elif request.headers.get("content-type", "").split(";")[0] != "application/json":
                response = JSONResponse({}, 403)
            else:
                decision = limiter.check(_rate_tier(path), client_key(request, proxies))
                if not decision.allowed:
                    response = JSONResponse(
                        {"detail": "请求过于频繁", "tier": decision.tier},
                        429,
                        headers={"Retry-After": str(max(1, int(decision.retry_after_s) + 1))},
                    )

        if response is None:
            response = await call_next(request)

        response.headers["Cache-Control"] = cache_control_for(
            request.url.path, response.status_code, request.url.query
        )
        response.headers["X-Request-Id"] = req_id
        for key, value in sec_headers.items():
            response.headers.setdefault(key, value)
        return response
