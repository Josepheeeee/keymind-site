"""AgentScope 边界。只在原有 Harness 成功核验后才允许本地结束专家推理。"""
import asyncio
import json
import re

from agentscope.agent import Agent, ReActConfig
from agentscope.message import TextBlock, ToolResultState, UserMsg
from agentscope.middleware import MiddlewareBase
from agentscope.model import ChatResponse
from agentscope.tool import FunctionTool, Toolkit, ToolMiddlewareBase
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.application.context import Usage
from backend.application.guard import VerificationError
from backend.domain.contracts import HarnessPolicy, MemoryLedger, TurnBlackboard, TurnDeadline
from backend.infrastructure.harness import HarnessToolMiddleware, ToolResilienceMiddleware, chunk
from backend.infrastructure.semantic_schema import export_criteria_tool_schema


def search_schema(v3=False, category=None):
    return export_criteria_tool_schema(v3=v3, category=category)


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    versionIds: list[str] = Field(max_length=3)
    refs: list[tuple[str, str]] = Field(max_length=3)

    @classmethod
    def parse_reply(cls, text):
        # 只允许一份完整 JSON。不能从多份候选、解释文字或工具指令中猜选。
        raw = (text or "").strip().removeprefix("\ufeff").strip()
        block = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", raw, re.I | re.S)
        try:
            result = cls.model_validate_json(block[1] if block else raw)
        except ValidationError as exc:
            code = exc.errors(include_input=False)[0]["type"]
            raise VerificationError("专家返回结构无效/" + code) from None
        if len(set(result.versionIds)) != len(result.versionIds) or len(
            set(result.refs)
        ) != len(result.refs):
            raise VerificationError("专家返回重复编号")
        return result

    @classmethod
    def from_tool(cls, data):
        return cls(versionIds=[r["versionId"] for r in data.get("items", [])],
                   refs=[(r["sourceId"], r["passageId"]) for r in data.get("refs", [])])


class VerifiedSelection(MiddlewareBase, ToolMiddlewareBase):
    """每个专家实例独享。多个工具或仍需取备选时保留正常推理路径。"""
    def __init__(self, ctx, terminal=False):
        self.ctx, self.terminal = ctx, terminal
        self.selection = None
        self.calls = 0

    async def on_tool_call(self, tool, input_kwargs, next_handler):
        ctx = self.ctx
        self.calls += 1
        limit = ctx.policy.dispatch_timeout_s if tool.name == "task_dispatch" else ctx.policy.tool_timeout_s
        async with asyncio.timeout(ctx.deadline.child_timeout(limit)):
            results = [r async for r in next_handler(**input_kwargs)]
        for result in results:
            raw = result.content[0].text
            ctx.usage.payload_bytes += len(raw.encode("utf-8"))
            if result.state == ToolResultState.SUCCESS:
                data = json.loads(raw)
                if self.terminal and tool.name in {"catalog_search", "compare_versions", "knowledge_search"}:
                    self.selection = Selection.from_tool(data)
                # 卡片已交给页面。模型只需要识别结果、引用和下一步状态。
                for key in ("items", "refs"):
                    if key in data:
                        data[key] = [{k: r[k] for k in ("versionId", "sourceId", "passageId")
                                      if k in r} for r in data[key]]
                result = chunk(data)
            yield result

    async def on_model_call(self, agent, input_kwargs, next_handler):
        self.ctx.guard.current()
        if self.calls == 1 and self.selection is not None:
            return ChatResponse([TextBlock(text=self.selection.model_dump_json())], is_last=True)
        async with asyncio.timeout(self.ctx.deadline.child_timeout(self.ctx.policy.turn_timeout_s)):
            response = await next_handler()
        self.ctx.record_usage(response)
        return response


class DispatchContext:
    def __init__(self, model, guard, page, catalog, knowledge, emit):
        self.model, self.guard, self.page = model, guard, page
        self.catalog, self.knowledge, self.emit = catalog, knowledge, emit
        self.policy = getattr(guard, "policy", HarnessPolicy.default())
        self.deadline = getattr(guard, "deadline", None) or TurnDeadline.from_budget(self.policy.turn_timeout_s)
        self.ledger = getattr(guard.session, "ledger", MemoryLedger())
        self.blackboard = TurnBlackboard()
        self.usage = Usage()
        self.query_result = self.confirmation = self.context_text = None

    def cancelled(self):
        return self.guard.cancelled

    @property
    def synthesis_model(self):
        # 仓库的 mock 提供方仅实现工具调用协议，不支持无工具的文本生成。
        if self.model is None or getattr(self.model, "model", None) == "mock":
            return None
        return self.generate

    def record_usage(self, response):
        if usage := getattr(response, "usage", None):
            self.usage.cached += usage.cache_input_tokens
            self.usage.output += usage.output_tokens

    def _tool(self, role, func, hook):
        v3 = getattr(self.catalog, "catalog_mode", "") == "v3"
        return FunctionTool(
            func,
            input_schema=search_schema(v3, category=self.page.category)
            if func.__name__ == "catalog_search"
            else None,
            is_concurrency_safe=True, is_read_only=True,
            middlewares=[hook, HarnessToolMiddleware(self.guard, role, self.emit),
                         ToolResilienceMiddleware(self.guard, self.policy.tool_timeout_s)],
        )

    async def invoke(self, role, func, args):
        """确定性派发也通过相同的权限、超时、输出和引用复核。"""
        hook = VerifiedSelection(self)
        stream = await self._tool(role, func, hook)(**args)
        result, = [r async for r in stream]
        self.guard.current()
        if result.state != ToolResultState.SUCCESS:
            raise VerificationError("确定性工具未通过核验")
        return json.loads(result.content[0].text)

    def agent(self, role, prompt, functions, iters, state=None, *, terminal=False):
        if self.model is None and role == "MainAgent":
            return None
        hook = VerifiedSelection(self, terminal)
        tools = [self._tool(role, func, hook) for func in functions]
        return Agent(
            name=role, system_prompt=prompt, model=self.model, toolkit=Toolkit(tools=tools),
            middlewares=[hook], state=state,
            react_config=ReActConfig(max_iters=self.policy.max_iters.get(role, iters),
                                     interruption_raise_cancelled_error=True),
        )

    chunk = staticmethod(chunk)
    selection = staticmethod(Selection.from_tool)

    async def reply(self, worker, name, text):
        if worker is None and self.model is None:
            return "help"
        msg = await worker.reply([UserMsg(name, text)])
        self.guard.current()
        return msg.get_text_content() or ""

    async def result(self, worker, demands):
        selection = Selection.parse_reply(await self.reply(worker, "main", demands))
        self.guard.verify(selection.versionIds, selection.refs)
        return selection

    async def generate(self, prompt):
        self.guard.current()
        response = await self.model(messages=[UserMsg("user", prompt)])
        self.guard.current()
        self.record_usage(response)
        return "".join(b.text for b in response.content if isinstance(b, TextBlock))
