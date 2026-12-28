import asyncio
import json
import time

from agentscope.message import TextBlock, ToolResultState
from agentscope.tool import ToolChunk, ToolMiddlewareBase

from backend.application.guard import (
    ALLOWED,
    Output,
    VerificationError,
    sanitize_tool_output,
)
from backend.application.summary import summarize


def chunk(payload, error=False):
    return ToolChunk(
        content=[TextBlock(text=json.dumps(payload, ensure_ascii=False))],
        state=ToolResultState.ERROR if error else ToolResultState.SUCCESS,
    )


class ToolResilienceMiddleware(ToolMiddlewareBase):
    def __init__(self, guard, timeout=6):
        self.guard = guard
        self.timeout = timeout

    async def on_tool_call(self, tool, input_kwargs, next_handler):
        s = self.guard.session
        key = (tool.name, input_kwargs.get("agent", ""))
        if s.until.get(key, 0) > time.monotonic():
            self.guard.diagnose("工具", tool.name, "执行", VerificationError("熔断中"))
            yield chunk({"error": "熔断中"}, True)
            return
        try:
            async with asyncio.timeout(
                32 if tool.name == "task_dispatch" else self.timeout
            ):
                async with s.slots:
                    # 排队期间页面或目录可能已经切换。
                    self.guard.current()
                    result = [c async for c in next_handler(**input_kwargs)]
                    self.guard.current()
                    if len(result) != 1 or result[0].state != ToolResultState.SUCCESS:
                        raise RuntimeError()
            s.failures[key] = 0
            yield result[0]
        except VerificationError:
            raise
        except Exception as exc:
            self.guard.current()
            self.guard.diagnose("工具", tool.name, "执行", exc)
            s.failures[key] += 1
            if s.failures[key] >= 3:
                s.until[key] = time.monotonic() + 15
            yield chunk({"error": "工具暂不可用"}, True)


class HarnessToolMiddleware(ToolMiddlewareBase):
    def __init__(self, guard, role, emit):
        self.guard = guard
        self.role = role
        self.emit = emit

    async def on_tool_call(self, tool, input_kwargs, next_handler):
        g = self.guard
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
            data = json.loads(results[0].content[0].text)
            out = Output.model_validate(data)
            ids = [v.versionId for v in out.items]
            refs = [(r.sourceId, r.passageId) for r in out.refs]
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
                    data["completedAgent"] = agent
                    if agent == "QueryAgent":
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
            yield chunk(sanitize_tool_output(data))
        except Exception as exc:
            g.current()
            g.failed.add(role)
            g.diagnose(
                role,
                tool.name if tool.name in ALLOWED[self.role] else "未知工具",
                stage,
                exc,
            )
            yield chunk(
                {"status": "unverified", "error": "[harness] 调用被拒或证据不足"}, True
            )
