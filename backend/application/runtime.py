"""运行时句柄与可序列化事件分开保存。"""
import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field

from backend.domain.contracts import (
    ContextHealthMetrics, HarnessPolicy, MemoryLedger, QueryTask, TurnBlackboard, TurnDeadline,
)
from backend.domain.ports import RunRecord, RunStore

from .guard import SequencingTracker, VerificationError
from .router import Route


@dataclass
class TurnGuard(SequencingTracker):
    recording: list | None = field(default=None, kw_only=True, repr=False)
    policy: HarnessPolicy | None = field(default=None, kw_only=True)
    deadline: TurnDeadline | None = field(default=None, kw_only=True)

    def pre(self, role, name, args):
        policy = self.policy
        if (name not in policy.allowed_tools.get(role, ())
                or policy.forbidden_arg_keys.intersection(args)
                or self.calls.total() >= policy.max_total_calls
                or name == "task_dispatch" and self.calls[name] >= policy.max_dispatch_calls):
            raise PermissionError()
        if name == "catalog_search":
            # 独立校验新字段，旧护栏仍核对 changes，原参数完整保留给工具和循环检测。
            if "changes" not in args or args.keys() - {"changes", "semanticQuery", "negativeExclusions"}:
                raise VerificationError("目录参数无效")
            QueryTask(criteriaDelta=args["changes"], semanticQuery=args.get("semanticQuery", ""),
                      negativeExclusions=args.get("negativeExclusions", []))
            args = {"changes": args["changes"]}
        super().pre(role, name, args)


@dataclass
class Run:
    request: object
    guard: TurnGuard
    store: RunStore
    record: RunRecord
    ledger: MemoryLedger
    route: Route
    input_hash: str
    blackboard: TurnBlackboard = field(default_factory=TurnBlackboard)
    health: ContextHealthMetrics | None = None
    signal: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None
    unsubscribe: Callable[[], None] | None = None

    @property
    def deadline(self):
        return self.guard.deadline

    @property
    def events(self):
        return self.record.events

    @property
    def status(self):
        return self.record.status

    @property
    def finished(self):
        return self.record.finished

    def emit(self, name, value):
        if self.finished or self.guard.cancelled:
            return
        if name == "clarify":
            self.record.status = "clarify"
        if name == "ui.patch":
            self.record.status = value["status"]
        common = dict(threadId=self.request.sessionId, runId=self.request.turnId)
        if name in ("RUN_STARTED", "RUN_FINISHED", "RUN_ERROR"):
            event = dict(type=name, **common, **value)
        elif name.startswith("step."):
            event = dict(type="STEP_STARTED" if name.endswith("start") else "STEP_FINISHED",
                         stepName=value)
        else:
            event = dict(type="CUSTOM", name=name, value=value,
                         criteriaRevision=self.guard.criteria, viewActionRevision=self.guard.view)
        self.store.append_event(self.request.sessionId, self.request.turnId, event)
        self.events.append(event)
        self.signal.set()

    def finish(self):
        if not self.finished:
            self.record.finished = True
            self.guard.session.loops.last.clear()
            if self.guard.cancelled:
                self.record.status = "cancelled"
            if self.unsubscribe:
                self.unsubscribe()
            self.signal.set()
            self.store.put(self.record)

    def stop(self):
        if not self.finished:
            self.guard.cancelled = True
            self.finish()
            if self.task:
                self.task.cancel()
