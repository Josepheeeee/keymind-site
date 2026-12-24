import asyncio
import time
from dataclasses import dataclass, field

from .agents import MainAgent
from .guard import SequencingTracker, Session


@dataclass
class Run:
    request: object
    guard: SequencingTracker
    events: list = field(default_factory=list)
    signal: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None
    finished: bool = False
    created: float = field(default_factory=time.monotonic)
    status: str = "ok"

    def emit(self, name, value):
        if self.finished or self.guard.cancelled:
            return
        if name == "clarify":
            self.status = "clarify"
        if name == "ui.patch":
            self.status = value["status"]
        common = dict(threadId=self.request.sessionId, runId=self.request.turnId)
        if name in ("RUN_STARTED", "RUN_FINISHED", "RUN_ERROR"):
            event = dict(type=name, **common, **value)
        elif name.startswith("step."):
            event = dict(
                type="STEP_STARTED" if name.endswith("start") else "STEP_FINISHED",
                stepName=value,
            )
        else:
            event = dict(
                type="CUSTOM",
                name=name,
                value=value,
                criteriaRevision=self.guard.criteria,
                viewActionRevision=self.guard.view,
            )
        self.events.append(event)
        self.signal.set()

    def stop(self):
        if self.finished:
            return
        self.guard.cancelled = True
        self.finished = True
        self.signal.set()
        self.task.cancel()


class Orchestrator:
    def __init__(self, catalog, knowledge, model, adapter):
        self.catalog, self.knowledge, self.model = catalog, knowledge, model
        self.adapter = adapter
        self.sessions = {}
        self.runs = {}

    def start(self, r):
        key = (r.sessionId, r.mode)
        runkey = (*key, r.turnId)
        now = time.monotonic()
        for k, v in list(self.runs.items()):
            if v.finished and now - v.created > 900:
                self.runs.pop(k)
        if runkey in self.runs:
            old = self.runs[runkey]
            if old.request.model_dump(exclude={"requestId", "cursor"}) != r.model_dump(
                exclude={"requestId", "cursor"}
            ):
                raise ValueError("轮次冲突")
            return old
        if len(self.runs) >= 512:
            raise ValueError("请求过多")
        self.sessions = {
            k: s for k, s in self.sessions.items() if any(i[:2] == k for i in self.runs)
        }
        s = self.sessions.setdefault(key, Session())
        if r.criteriaRevision < s.criteria or r.viewActionRevision < s.view:
            raise ValueError("页面已更新，请重新确认具体型号")
        for k, run in self.runs.items():
            if k[:2] == key:
                run.stop()
        s.loops.last.clear()
        s.view, s.criteria = r.viewActionRevision, r.criteriaRevision
        run = Run(
            r,
            SequencingTracker(
                s,
                s.view,
                s.criteria,
                self.catalog.revision,
                temporary=r.mode == "temporary",
            ),
        )
        self.runs[runkey] = run
        run.task = asyncio.create_task(self.execute(run))
        return run

    def cancel(self, r, turn):
        key = (r.sessionId, r.mode)
        for k, run in list(self.runs.items()):
            if k[:2] == key and (
                k[2] == turn or r.reason == "exit" and r.mode == "temporary"
            ):
                run.stop()
                if r.reason == "exit" and r.mode == "temporary":
                    self.runs.pop(k)
                    self.sessions.pop(key, None)

    async def execute(self, run):
        r = run.request
        run.emit("RUN_STARTED", {})
        try:
            ctx = self.adapter(
                self.model,
                run.guard,
                r.pageSnapshot,
                self.catalog,
                self.knowledge,
                run.emit,
            )
            async with asyncio.timeout(50):
                await MainAgent(ctx).run(r.message)
            if run.guard.failed:
                run.status = "unverified"
                for role in sorted(run.guard.failed):
                    run.emit(
                        "text.delta",
                        "术语解释暂不可用"
                        if role == "RAGAgent"
                        else "查询暂未完成，请重试。",
                    )
            run.emit("run.end", {"status": run.status})
            run.emit("RUN_FINISHED", {})
        except Exception as exc:
            run.guard.diagnose("MainAgent", "run", "执行", exc)
            run.emit(
                "RUN_ERROR",
                dict(message="结果未核验或服务暂不可用，请重试。", code="unverified"),
            )
        finally:
            run.finished = True
            run.signal.set()
