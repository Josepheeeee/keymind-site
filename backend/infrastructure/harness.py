import asyncio
import json
import math
import time
from collections import Counter
from contextlib import suppress
from dataclasses import dataclass
from threading import Lock

import httpx
from agentscope.message import TextBlock, ToolResultState
from agentscope.tool import ToolChunk, ToolMiddlewareBase

from backend.application.guard import (
    Output,
    VerificationError,
    sanitize_tool_output,
)
from backend.application.summary import summarize
from backend.domain.contracts import HarnessPolicy, TurnDeadline
from backend.domain.ports import CostBreaker, TelemetrySink
from backend.infrastructure.telemetry import safe_span


def _transient(exc: Exception) -> bool:
    if isinstance(
        exc,
        (VerificationError, PermissionError, httpx.LocalProtocolError, httpx.UnsupportedProtocol),
    ):
        return False
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    if isinstance(status, int):
        return 500 <= status < 600
    return isinstance(exc, (OSError, EOFError, httpx.TransportError, httpx.StreamError))


@dataclass
class _Permit:
    registry: "CircuitBreakerRegistry"
    key: object
    generation: int
    finished: bool = False

    def success(self):
        self.registry._finish(self, "success")

    def failure(self, exc: Exception):
        self.registry._finish(self, "failure" if _transient(exc) else "cancel")

    def cancel(self):
        self.registry._finish(self, "cancel")


_POLICY = HarnessPolicy.default()


class CircuitBreakerRegistry:
    """按上游隔离的三态熔断器。锁只覆盖准入和结算，不跨越 I/O。"""

    def __init__(
        self,
        threshold=_POLICY.circuit_failure_threshold,
        cooldown_s=_POLICY.circuit_cooldown_s,
        *,
        clock=time.monotonic,
        failures=None,
        until=None,
    ):
        if type(threshold) is not int or threshold < 1:
            raise ValueError("熔断次数必须为正整数")
        if not math.isfinite(cooldown_s) or cooldown_s < 0:
            raise ValueError("熔断冷却时间无效")
        self.threshold = threshold
        self.cooldown_s = cooldown_s
        self._clock = clock
        self._lock = Lock()
        self._failures = failures if failures is not None else Counter()
        self._until = until if until is not None else {}
        self._probes = set()
        self._generation = Counter()

    def _state(self, key):
        if key not in self._until:
            return "closed"
        return "open" if self._clock() < self._until[key] else "half_open"

    def state(self, key) -> str:
        with self._lock:
            return self._state(key)

    def acquire(self, key) -> _Permit | None:
        with self._lock:
            state = self._state(key)
            if state == "open" or key in self._probes:
                return None
            if state == "half_open":
                self._probes.add(key)
            return _Permit(self, key, self._generation[key])

    def _finish(self, permit, outcome):
        key = permit.key
        with self._lock:
            # 熔断前启动的并发调用即使晚到，也不能替半开探测关闭熔断器。
            if permit.finished or permit.generation != self._generation[key]:
                return
            permit.finished = True
            self._probes.discard(key)
            if outcome == "success":
                self._failures[key] = 0
                self._until.pop(key, None)
            elif outcome == "failure":
                self._failures[key] += 1
                if key in self._until or self._failures[key] >= self.threshold:
                    self._generation[key] += 1
                    self._until[key] = self._clock() + self.cooldown_s


def _session_registry(guard):
    session = guard.session
    if session.breaker_registry is None:
        session.breaker_registry = CircuitBreakerRegistry(
            guard.policy.circuit_failure_threshold,
            guard.policy.circuit_cooldown_s,
            failures=session.failures,
            until=session.until,
        )
    return session.breaker_registry


def chunk(payload, error=False):
    return ToolChunk(
        content=[TextBlock(text=json.dumps(payload, ensure_ascii=False))],
        state=ToolResultState.ERROR if error else ToolResultState.SUCCESS,
    )


class ToolResilienceMiddleware(ToolMiddlewareBase):
    def __init__(
        self,
        guard,
        timeout=None,
        *,
        registry: CircuitBreakerRegistry | None = None,
        deadline: TurnDeadline | None = None,
        telemetry: TelemetrySink | None = None,
        cost_breaker: CostBreaker | None = None,
    ):
        self.guard = guard
        self.timeout = guard.policy.tool_timeout_s if timeout is None else timeout
        self.registry = registry if registry is not None else _session_registry(guard)
        self.deadline = deadline if deadline is not None else guard.deadline
        self.telemetry = telemetry if telemetry is not None else guard.telemetry
        self.cost_breaker = cost_breaker if cost_breaker is not None else guard.cost_breaker

    async def on_tool_call(self, tool, input_kwargs, next_handler):
        started = time.monotonic()
        status = "cancelled"
        try:
            with safe_span(self.telemetry, "harness.tool", {"tool": tool.name}):
                result, status = await self._execute(tool, input_kwargs, next_handler)
        except TimeoutError:
            status = "deadline"
            raise
        except VerificationError:
            status = "rejected"
            raise
        finally:
            with suppress(Exception):
                self.telemetry.observe_histogram(
                    "keymind_tool_duration_seconds", time.monotonic() - started,
                    {"status": status},
                )
        if status != "ok":
            with suppress(Exception):
                self.telemetry.inc_counter("keymind_fallback_total", {"reason": status})
        yield result

    async def _execute(self, tool, input_kwargs, next_handler):
        self.guard.current()
        dispatch = tool.name == "task_dispatch"
        timeout = self.guard.policy.dispatch_timeout_s if dispatch else self.timeout
        if self.deadline is not None:
            timeout = self.deadline.child_timeout(timeout)
        key = (tool.name, input_kwargs.get("agent", ""))
        permit = self.registry.acquire(key)
        if permit is None:
            self.guard.diagnose("工具", tool.name, "执行", VerificationError("熔断中"))
            return chunk({"error": "熔断中"}, True), "circuit_open"
        executing = False
        try:
            async with asyncio.timeout(timeout):
                async with self.guard.session.slots:
                    # 排队期间页面或目录可能已经切换。
                    self.guard.current()
                    if (
                        dispatch
                        and self.cost_breaker is not None
                        and not self.cost_breaker.allow()
                    ):
                        self.guard.diagnose(
                            "工具", tool.name, "预算", VerificationError("模型额度不足")
                        )
                        return chunk({"error": "模型额度不足"}, True), "cost_limit"
                    executing = True
                    result = [c async for c in next_handler(**input_kwargs)]
                    self.guard.current()
                    if len(result) != 1 or result[0].state != ToolResultState.SUCCESS:
                        raise RuntimeError()
            permit.success()
            return result[0], "ok"
        except VerificationError:
            raise
        except Exception as exc:
            self.guard.current()
            if executing:
                permit.failure(exc)
            self.guard.diagnose("工具", tool.name, "执行", exc)
            return chunk({"error": "工具暂不可用"}, True), "tool_error"
        finally:
            permit.cancel()


class HarnessToolMiddleware(ToolMiddlewareBase):
    def __init__(self, guard, role, emit):
        self.guard = guard
        self.role = role
        self.emit = emit

    async def on_tool_call(self, tool, input_kwargs, next_handler):
        g = self.guard
        recording = getattr(g, "recording", None)
        raw = delivery = None
        stage = "权限与顺序"
        target = input_kwargs.get("agent")
        role = target if target in ("QueryAgent", "RAGAgent") else self.role
        try:
            g.pre(self.role, tool.name, input_kwargs)
            stage = "工具执行"
            results = [c async for c in next_handler(**input_kwargs)]
            g.current()
            if len(results) != 1 or results[0].state != ToolResultState.SUCCESS:
                raise VerificationError("工具未返回成功结果")
            stage = "输出结构"
            raw = results[0].content[0].text
            data = json.loads(raw)
            out = Output.model_validate(data)
            ids = [v.versionId for v in out.items]
            refs = [(r.sourceId, r.passageId) for r in out.refs]
            if self.role in ("QueryAgent", "RAGAgent") and out.status not in ("ok", "empty"):
                raise VerificationError("子工具未返回已核验结果")
            if self.role == "QueryAgent":
                if (
                    refs
                    or (not ids) != (out.status == "empty")
                    or out.total is None
                    or out.total < len(ids)
                ):
                    raise VerificationError("商品数量、状态或字段不一致")
                if out.baseline:
                    g.verified_version_ids.add(out.baseline.versionId)
                    g.facts.append(data["baseline"])
                g.facts.extend(data["items"])
                g.verified_version_ids.update(ids)
            elif self.role == "RAGAgent":
                if ids or (not refs) != (out.status == "empty"):
                    raise VerificationError("知识状态或字段不一致")
                if tool.name == "read_knowledge_evidence":
                    key = (input_kwargs.get("sourceId"), input_kwargs.get("passageId"))
                    g.verify([], [key])
                    if refs != [key]:
                        raise VerificationError("回查出处与请求不一致")
                g.passages.extend(data["refs"])
                g.verified_evidence_refs.update(refs)
            else:
                g.verify(ids, refs)
            stage = "重复调用"
            if g.session.loops.check(
                self.role, tool.name, input_kwargs, g.revision, data
            ):
                data["notice"] = "[harness] 请依据已有结果收口"
            metadata = results[0].metadata
            if self.role == "MainAgent":
                if tool.name == "task_dispatch":
                    stage = "派发证据复核"
                    agent, delivery = metadata["delivery"]
                    if agent != role:
                        raise VerificationError("派发角色不一致")
                    if delivery["status"] != data["status"]:
                        raise VerificationError("派发状态不一致")
                    data["completedAgent"] = agent
                    if agent == "QueryAgent":
                        # 对比场景可另附一次已核验的备选，搜索场景则把备选包含在返回行中。
                        rows = delivery["items"]
                        if delivery.get("alternative") and len(ids) > len(rows):
                            rows = [*rows, delivery["alternative"]]
                        if data.get("items", []) != rows or refs:
                            raise VerificationError("派发商品与交付内容不一致")
                        conclusion = summarize(g, delivery, data.get("baseline"))
                        if delivery.get("confirm"):
                            data["status"] = "propose"
                            data["notice"] = (
                                "已展示确认卡。禁止重派，直接回复 done，等待用户决定。"
                            )
                        elif ids and g.calls["task_dispatch"] == 1:
                            data["notice"] = (
                                "QueryAgent 已完成，禁止重派。仅当知识问题依赖候选时，"
                                "将已核验的 versionId 和具体问题一并传给 RAGAgent。"
                                "仅明确要求选定或写入时可提议操作。否则只回复 done。"
                            )
                        else:
                            data["notice"] = "本轮派发已结束，禁止重派。只回复 done。"
                        self.emit(
                            "ui.propose" if delivery.get("confirm") else "ui.patch",
                            sanitize_tool_output(delivery),
                        )
                        self.emit("text.delta", sanitize_tool_output(conclusion))
                    else:
                        if ids or data.get("refs", []) != delivery["refs"]:
                            raise VerificationError("派发出处与交付内容不一致")
                        g.verify(
                            [],
                            [(v["sourceId"], v["passageId"]) for v in delivery["refs"]],
                        )
                        if any(v not in g.passages for v in delivery["refs"]):
                            raise VerificationError("引用内容与本轮摘录不一致")
                        data["notice"] = (
                            "RAGAgent 已完成，即使没有依据也禁止重派、查商品或改页面。"
                            "立即只回复 done。"
                        )
                        self.emit("evidence.refs", sanitize_tool_output(delivery))
                elif tool.name == "show_clarification":
                    self.emit("clarify", out.action)
                else:
                    self.emit("ui.propose", metadata["proposal"])
            data.pop("baseline", None)
            if self.role == "QueryAgent":
                data["selection"] = {"versionIds": ids, "refs": []}
            reply = chunk(sanitize_tool_output(data))
            if recording is not None:
                recording.append((self.role, tool.name, input_kwargs, raw, delivery, data["status"]))
            yield reply
        except Exception as exc:
            g.current()
            if recording is not None:
                recording.append((self.role, tool.name, input_kwargs, raw, delivery, None))
            g.failed.add(role)
            with suppress(Exception):
                g.telemetry.inc_counter("keymind_harness_reject_total", {"reason": stage})
            g.diagnose(
                role,
                tool.name if tool.name in g.policy.allowed_tools.get(self.role, ()) else "未知工具",
                stage,
                exc,
            )
            yield chunk(
                {"status": "unverified", "error": "[harness] 调用被拒或证据不足"}, True
            )
