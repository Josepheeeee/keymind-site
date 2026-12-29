"""对已初始化的 SDK 会话提供 JSON 接口，协议、工具和超时错误统一为 MCPError。"""

import asyncio
import json
import math
from contextlib import AsyncExitStack, asynccontextmanager

import anyio
from mcp import ClientSession, MCPError, StdioServerParameters, stdio_client, types
from mcp.server import Server
from mcp.shared.memory import create_client_server_memory_streams
from pydantic import ValidationError

from backend.domain.contracts import HarnessPolicy


_POLICY = HarnessPolicy.default()
_TIMEOUT = _POLICY.tool_timeout_s


@asynccontextmanager
async def _memory_transport(server: Server):
    async with create_client_server_memory_streams() as (client, peer), anyio.create_task_group() as group:
        group.start_soon(server.run, *peer, server.create_initialization_options())
        try:
            yield client
        finally:
            group.cancel_scope.cancel()


def _json_object(text: str) -> dict:
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise MCPError(types.INTERNAL_ERROR, "MCP 响应不是有效的 JSON 对象")
    return data


class KeyMindMcpClient:
    """外部会话由调用方关闭。in_memory 和 stdio 上下文则自行管理连接与握手。"""

    def __init__(self, session: ClientSession, *, timeout_s: float = _TIMEOUT):
        if not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ValueError("MCP 超时必须为有限正数")
        self._session = session
        self._timeout_s = timeout_s

    @classmethod
    def in_memory(cls, server: Server, *, timeout_s: float = _TIMEOUT):
        return cls._connect(_memory_transport(server), timeout_s, timeout_s)

    @classmethod
    def stdio(cls, params: StdioServerParameters, *, timeout_s: float = _TIMEOUT,
              startup_timeout_s: float = _POLICY.turn_timeout_s):
        """子进程首次加载 SDK 和快照的握手期限独立于单次工具调用。"""
        return cls._connect(stdio_client(params), timeout_s, startup_timeout_s)

    @classmethod
    @asynccontextmanager
    async def _connect(cls, transport, timeout_s, startup_timeout_s):
        if not math.isfinite(startup_timeout_s) or startup_timeout_s <= 0:
            raise ValueError("MCP 启动超时必须为有限正数")
        # 独立关闭 SDK 的任务组，防止调用方抛出的 MCPError 被包装为 ExceptionGroup。
        stack = AsyncExitStack()
        try:
            try:
                streams = await stack.enter_async_context(transport)
                session = await stack.enter_async_context(ClientSession(*streams))
            except OSError as exc:
                raise MCPError(types.CONNECTION_CLOSED, "无法启动 MCP 传输") from exc
            client = cls(session, timeout_s=timeout_s)
            await client._request(session.initialize(), timeout_s=startup_timeout_s)
            yield client
        finally:
            await stack.aclose()

    async def _request(self, request, *, timeout_s=None):
        try:
            async with asyncio.timeout(timeout_s if timeout_s is not None else self._timeout_s):
                return await request
        except TimeoutError as exc:
            raise MCPError(types.REQUEST_TIMEOUT, "MCP 请求超时", {"kind": "timeout"}) from exc
        except (OSError, anyio.BrokenResourceError, anyio.ClosedResourceError, anyio.EndOfStream) as exc:
            raise MCPError(types.CONNECTION_CLOSED, "MCP 连接已关闭") from exc

    async def list_tools(self) -> list[types.Tool]:
        return (await self._request(self._session.list_tools())).tools

    async def list_resources(self) -> list[types.Resource]:
        return (await self._request(self._session.list_resources())).resources

    async def call_tool(self, name: str, arguments: dict) -> dict:
        result = await self._request(self._session.call_tool(name, arguments))
        payload = result.structured_content
        if payload is None and result.content and isinstance(result.content[0], types.TextContent):
            payload = _json_object(result.content[0].text)
        if not isinstance(payload, dict):
            raise MCPError(types.INTERNAL_ERROR, "缺少工具 JSON 结果")
        if result.is_error:
            try:
                error = types.ErrorData.model_validate(payload.get("error"), strict=True)
            except ValidationError:
                raise MCPError(types.INTERNAL_ERROR, "工具错误格式无效") from None
            raise MCPError.from_error_data(error)
        return payload

    async def read_resource(self, uri: str) -> dict:
        result = await self._request(self._session.read_resource(uri))
        if len(result.contents) != 1 or not isinstance(result.contents[0], types.TextResourceContents):
            raise MCPError(types.INTERNAL_ERROR, "需要单个 JSON 文本资源")
        return _json_object(result.contents[0].text)
