"""由 ASGI 生命周期持有预热任务。每个服务仍负责自己的缓存和连接。"""

import asyncio
import logging
import os
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from typing import Protocol

logger = logging.getLogger(__name__)


class Warmable(Protocol):
    async def warmup(self) -> None: ...


@contextmanager
def quiet_warmup_logs():
    """只屏蔽本次预热的底层请求日志，保留并发业务请求及应用层的脱敏告警。"""
    warming = ContextVar("warming", default=False)

    def normal_request(record):
        return not warming.get()

    transports = [
        logging.getLogger(name) for name in (
            "httpx", "httpcore.connection", "httpcore.http11", "httpcore.http2",
            "httpcore.proxy", "httpcore.socks", "dashscope._logging.transport",
            "dashscope._logging.response", "dashscope._logging.parse",
        )
    ]
    for transport in transports:
        transport.addFilter(normal_request)
    token = warming.set(True)
    try:
        yield
    finally:
        warming.reset(token)
        for transport in transports:
            transport.removeFilter(normal_request)


async def _run(name: str, service: Warmable):
    try:
        await service.warmup()
    except Exception as exc:
        # 异常正文、堆栈和请求都可能包含凭据、URL 或转写。
        logger.warning("%s 预热失败 %s", name, type(exc).__name__)


@asynccontextmanager
async def startup_warmup(**services: Warmable | None):
    if os.getenv("KEYMIND_STARTUP_WARMUP", "1") == "0":
        yield
        return

    tasks = [
        asyncio.create_task(_run(name, service), name=f"warmup:{name}")
        for name, service in services.items() if service is not None
    ]
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
