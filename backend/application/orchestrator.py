"""会话排序、运行端口与单轮生命周期。HTTP 和模型实现均在外层装配。"""
import asyncio
import logging
import os
import time

from backend.domain.contracts import (
    AgentTraceStep, HarnessPolicy, QueryTask, TurnDeadline, compute_payload_hash,
)
from backend.domain.ports import (
    CancelBus, CostBreaker, InMemoryCancelBus, InMemoryRunStore, NoOpTelemetrySink, RunRecord, RunStore,
    TelemetrySink,
)

from .agents import DispatchDAG, MainAgent
from .context import build_context, record_health
from .delivery import TurnDelivery, resolve_action
from .funnel import choose_best_clarification, expire_stale_confirmations
from .memory import hydrate_session
from .query import candidate_pool
from .router import is_open_recommendation, pre_route
from .runtime import Run, TurnGuard


class Orchestrator:
    def __init__(self, catalog, knowledge, model, adapter, run_store: RunStore | None = None,
                 cancel_bus: CancelBus | None = None, telemetry: TelemetrySink | None = None,
                 policy: HarnessPolicy | None = None, cost_breaker: CostBreaker | None = None):
        self.catalog, self.knowledge, self.model, self.adapter = catalog, knowledge, model, adapter
        self.run_store = run_store if run_store is not None else InMemoryRunStore()
        self.cancel_bus = cancel_bus if cancel_bus is not None else InMemoryCancelBus()
        self.telemetry = telemetry if telemetry is not None else NoOpTelemetrySink()
        self.policy = policy or HarnessPolicy.default()
        self.cost_breaker = cost_breaker
        self.sessions = {}
        self.runs = {}

    def start(self, r, *, memory_ledger=None, preview_handover=None, proposal_id=None, payload_hash=None):
        key = (r.sessionId, r.turnId)
        inputs = dict(memoryLedger=memory_ledger, previewHandover=preview_handover,
                      proposalId=proposal_id, payloadHash=payload_hash)
        inputs = {k: getattr(r, k, None) if v is None else v for k, v in inputs.items()}
        digest = compute_payload_hash({
            k: v.model_dump() if hasattr(v, "model_dump") else v for k, v in inputs.items()
        })
        now = time.time()
        self.run_store.delete_expired(now=now)
        for k, v in list(self.runs.items()):
            if v.finished and now - v.record.created_at >= 900:
                self.runs.pop(k)
        if old := self.runs.get(key):
            ignore = {"requestId", "cursor"}
            if old.input_hash != digest or old.request.model_dump(exclude=ignore) != r.model_dump(exclude=ignore):
                raise ValueError("轮次冲突")
            return old
        if self.run_store.count() >= 512 or self.run_store.get(*key):
            raise ValueError("请求过多或轮次冲突")
        active = self.run_store.active_sessions()
        self.sessions = {k: s for k, s in self.sessions.items() if k in active}
        deadline = TurnDeadline.from_budget(self.policy.turn_timeout_s)
        s = self.sessions.get(r.sessionId)
        if s is None:
            raw = inputs["memoryLedger"]
            s = hydrate_session({} if raw is None else raw, self.catalog, self.knowledge)
        if r.criteriaRevision < s.criteria or r.viewActionRevision < s.view:
            raise ValueError("页面已更新，请重新确认具体型号")
        if s.ledger.catalogRevision != self.catalog.revision:
            s.ledger = hydrate_session(s.ledger, self.catalog, self.knowledge).ledger
        ledger = expire_stale_confirmations(s.ledger, r.criteriaRevision, self.catalog.revision)
        route = pre_route(
            r.message, r.pageSnapshot, ledger, inputs["previewHandover"],
            criteria_revision=r.criteriaRevision, catalog_revision=self.catalog.revision,
            proposal_id=inputs["proposalId"], payload_hash=inputs["payloadHash"],
        )
        for (session, _), run in self.runs.items():
            if session == r.sessionId:
                run.stop()
        self.sessions[r.sessionId] = s
        s.loops.last.clear()
        s.view, s.criteria = r.viewActionRevision, r.criteriaRevision
        guard = TurnGuard(
            s, s.view, s.criteria, self.catalog.revision,
            active_revision=lambda: self.catalog.revision,
            policy=self.policy, deadline=deadline,
            telemetry=self.telemetry, cost_breaker=self.cost_breaker,
        )
        run = Run(r, guard, self.run_store, RunRecord(*key), ledger, route, digest)
        self.run_store.put(run.record)
        self.runs[key] = run
        loop = asyncio.get_running_loop()
        run.unsubscribe = self.cancel_bus.subscribe(*key, lambda: loop.call_soon_threadsafe(run.stop))
        run.task = loop.create_task(self.execute(run))
        return run

    def cancel(self, r, turn):
        self.cancel_bus.publish_cancel(r.sessionId, turn)
        if run := self.runs.get((r.sessionId, turn)):
            run.stop()

    async def _dispatch(self, ctx, route, message):
        if route.kind == "help":
            ctx.emit("text.delta", route.text)
        elif route.kind == "confirmation":
            if task := resolve_action(ctx, route.confirmation):
                await DispatchDAG(ctx).run(task)
        elif route.kind == "query":
            await DispatchDAG(ctx).run(route.task)
        else:
            if is_open_recommendation(message):
                dimension = choose_best_clarification(
                    await candidate_pool(ctx), ctx.page.criteria, ctx.ledger.askedClarifications,
                )
                if dimension:
                    ctx.emit("clarify", dimension)
                    return
                if ctx.model is None:
                    await DispatchDAG(ctx).run(QueryTask())
                    return
            await MainAgent(ctx).run(message)

    async def execute(self, run):
        r, g = run.request, run.guard
        directory = os.getenv("KEYMIND_RECORD_CASSETTE_DIR")
        if directory:
            g.recording = []
            initial_ledger = run.ledger
        run.emit("RUN_STARTED", {})
        ctx = None
        try:
            g.current()
            ctx = self.adapter(self.model, g, r.pageSnapshot, self.catalog, self.knowledge, run.emit)
            ctx.deadline, ctx.policy = run.deadline, self.policy
            ctx.ledger, ctx.blackboard = run.ledger, run.blackboard
            ctx.emit = delivery = TurnDelivery(ctx, run.emit)
            ctx.context_text, run.health = build_context(
                ctx.page, ctx.ledger, r.message, history_turns=g.session.turns, policy=self.policy,
            )
            started = time.monotonic()
            async with asyncio.timeout(run.deadline.remaining()):
                await self._dispatch(ctx, run.route, r.message)
                await delivery.conclude(r.message, synthesize=run.route.kind == "dag_agent")
                g.current()
                run.ledger = delivery.remember(r.turnId, run.route.kind)
                g.session.ledger = run.ledger
                g.session.turns += 1
            duration_ms = round((time.monotonic() - started) * 1000, 1)
            evidence_ids = list(run.blackboard.facts) + [
                f"{s}/{p}" for s, p in run.blackboard.passages
            ]
            step = AgentTraceStep(
                stepId=f"{r.turnId}:{run.route.kind}",
                name=run.route.kind,
                status="degraded" if g.failed else "completed",
                durationMs=duration_ms,
                detail=run.ledger.funnelStage,
                evidenceIds=evidence_ids,
            )
            run.emit("trace.step", step.model_dump())
            run.emit("memory.ledger", run.ledger.model_dump())
            self.telemetry.observe_histogram(
                "keymind_agent_turn_duration_seconds",
                duration_ms / 1000.0,
                {"status": "degraded" if g.failed else run.status},
            )
            if g.failed:
                run.record.status = "unverified"
                for role in sorted(g.failed):
                    run.emit("text.delta", "术语解释暂不可用" if role == "RAGAgent" else "查询暂未完成，请重试。")
            run.health = ctx.usage.metrics(run.health)
            run.emit("context.health", run.health.model_dump())
            run.emit("run.end", {"status": run.status})
            run.emit("RUN_FINISHED", {})
        except asyncio.CancelledError:
            g.cancelled = True
            raise
        except Exception as exc:
            g.diagnose("MainAgent", "run", "执行", exc)
            run.record.status = "unverified"
            run.emit("RUN_ERROR", dict(message="结果未核验或服务暂不可用，请重试。", code="unverified"))
        finally:
            run.finish()
            if run.health:
                if g.cancelled or run.status == "unverified":
                    run.health = ctx.usage.metrics(run.health)
                try:
                    record_health(run.health, self.telemetry)
                except Exception as exc:
                    g.diagnose("MainAgent", "telemetry", "记录", exc)
            if directory:
                calls, g.recording = g.recording, None
                if (g.failed or run.status in {"unverified", "failed", "degraded"}
                        or os.getenv("KEYMIND_RECORD_CASSETTE_ALL") == "1"):
                    try:
                        from backend.infrastructure.replay import record_turn

                        await asyncio.to_thread(record_turn, directory, run, initial_ledger, calls)
                    except Exception:
                        logging.getLogger(__name__).warning("本轮脱敏回放保存失败")
