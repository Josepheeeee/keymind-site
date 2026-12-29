"""Wave 1-1 离线门禁。模型与 V3 数据均为本地替身。"""
import asyncio
import json
import sqlite3
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from threading import get_ident
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from agentscope.credential import OpenAICredential
from agentscope.message import TextBlock
from agentscope.model import ChatResponse, ChatUsage, OpenAIChatModel
from pydantic import ValidationError

from backend.application.agents import DispatchDAG, QueryAgent, RAGAgent
from backend.application.catalog import CatalogQueryUseCase
from backend.application.context import (
    append_summary, build_context, distill_observation, estimate_tokens, record_health,
)
from backend.application.delivery import TurnDelivery
from backend.application.funnel import (
    advance_stage, arbitrate_blackboard, choose_best_clarification, create_confirmation,
    expire_stale_confirmations, resolve_confirmation,
)
from backend.application.guard import SequencingTracker, Session
from backend.application.memory import apply_exclusions, hydrate_session
from backend.application.orchestrator import Orchestrator
from backend.application.query import merge_criteria
from backend.application.relaxation import probe_relaxations
from backend.application.router import is_open_recommendation, pre_route
from backend.application.runtime import TurnGuard
from backend.application.summary import summarize
from backend.application.synthesizer import GroundedSynthesizer, verify_grounded_text
from backend.domain.catalog import OfficialOffer, SearchCriteria, Version
from backend.domain.contracts import (
    BlackboardConflict, RelaxationOption,
    HarnessPolicy, MemoryLedger, NegativeExclusion, PreviewHandover, QueryTask,
    RagTask, TurnBlackboard, TurnDeadline,
)
from backend.domain.ports import InMemoryCancelBus, InMemoryRunStore
from backend.experimental_v3 import recall
from backend.experimental_v3.ingest import build_catalog
from backend.infrastructure.agentscope_adapter import DispatchContext, VerifiedSelection
from backend.infrastructure.catalog_v3_adapter import CatalogV3UseCase
from backend.infrastructure.harness import chunk
from backend.infrastructure.knowledge import Knowledge
from backend.infrastructure.store import snapshot
from backend.presentation.api import Page, Turn
from backend.test_catalog_v3 import block, product, spec


class MemoryTests(unittest.TestCase):
    def test_exclusion_aliases_and_unknown_core_values(self):
        for field, value, matched, allowed in [
            ("color", "黑色", "曜石黑", "白色"), ("brand", "KM", "km", "DD"),
            ("layout", "TKL", "87%", "75%"), ("switchType", "linear", "linear", "tactile"),
            ("caseMaterial", "wood", "wood", "plastic"), ("versionId", "K03", "K03", "K04"),
        ]:
            rules = [NegativeExclusion(field=field, value=value)]
            rows = [{field: v} for v in (matched, "未知", None, allowed)]
            self.assertEqual(apply_exclusions(rows, rules), rows[-1:])

    def test_nested_fake_card_does_not_survive_hydration(self):
        catalog = SimpleNamespace(revision="new", by_id={})
        raw = {"recentTurns": [dict(turnId="1", intent="x", summary="",
                                   criteriaDiff={"layout": {"priceFen": 1}})]}
        with self.assertRaises(ValidationError):
            hydrate_session(raw, catalog, None)

    def test_revalidate_nested_ids_and_do_not_restore_old_prices(self):
        catalog = SimpleNamespace(revision="new", by_id={"K01": object()})
        cards = [{"passageId": p} for p in ("current", "revoked")]
        knowledge = SimpleNamespace(cards=cards, valid=lambda c: c is cards[0])
        raw = dict(
            catalogRevision="old", rejectedVersionIds=["gone"],
            negativeExclusions=[dict(field="versionId", value="removed")],
            recentTurns=[dict(turnId="t", intent="query", summary="K99 1元",
                              resolvedVersionIds=["K01", "K99"],
                              citedPassageIds=["current", "revoked", "absent"])],
            pendingConfirmations=[dict(proposalId="1", kind="select_version",
                expiresAtRevision=1, catalogRevision="old", payloadHash="x",
                payload={"items": [{"versionId": "K88", "priceFen": 1}]})],
        )
        ledger = hydrate_session(raw, catalog, knowledge).ledger
        self.assertEqual(set(ledger.staleVersionIds), {"K99", "K88", "gone", "removed"})
        self.assertEqual(set(ledger.stalePassageIds), {"revoked", "absent"})
        self.assertEqual(ledger.recentTurns[0].resolvedVersionIds, ["K01"])
        self.assertEqual(ledger.recentTurns[0].citedPassageIds, ["current"])
        self.assertNotIn("1元", ledger.model_dump_json())
        self.assertEqual(ledger.pendingConfirmations[0].status, "expired")
        for bad in ({"extra": 1}, {"schemaVersion": "1"}, {"recentTurns": [
                dict(turnId="1", intent="x", summary="", criteriaDiff={"maxFen": 12.3})]}):
            with self.assertRaises(ValidationError):
                hydrate_session(bad, catalog, knowledge)

    def test_exclusions_cover_core_and_legacy_fields(self):
        rows = [dict(versionId="a", colorFamily="黑色"), dict(versionId="b", brand="KM"),
                dict(versionId="c", layout="75%"), dict(versionId="d",
                coreSpecs={"switch_type": {"value": "linear"}}), dict(versionId="e"),
                dict(versionId="f", colorFamily="白色", brand="BB", layout="60%",
                     switchType="tactile")]
        rules = [NegativeExclusion(field=k, value=v) for k, v in
                 [("color", "黑色"), ("brand", "km"), ("layout", "75%"),
                  ("switchType", "linear"), ("versionId", "e")]]
        self.assertEqual(apply_exclusions(rows, rules), rows[-1:])
        self.assertEqual(len(rows), 6)

    def test_compact_15_turns_preserves_constraints_and_telemetry(self):
        page = Page(category="keyboard", criteria=SearchCriteria(maxFen=45000, quiet=False))
        ledger = MemoryLedger(
            negativeExclusions=[dict(field="color", value="黑色")],
            pendingConfirmations=[dict(proposalId="p", kind="select_version",
                expiresAtRevision=1, catalogRevision="cat", payloadHash="token")],
        )
        for i in range(15):
            payload = dict(items=[dict(versionId=f"K{i}", longTailSpecs="泄露" * 3000)],
                           refs=[dict(passageId="passage", body="正文" * 4000)],
                           summary="测量" * 800, criteriaDiff={"maxFen": i * 100})
            turn = distill_observation(str(i), "query", payload)
            self.assertLessEqual(estimate_tokens(turn.model_dump_json()), 80)
            self.assertEqual(turn.resolvedVersionIds, [f"K{i}"])
            ledger = append_summary(ledger, turn)
        text, metrics = build_context(page, ledger, "推荐", history_turns=15)
        body = json.loads(text)
        self.assertLessEqual(estimate_tokens(text), 3500)
        self.assertEqual(metrics.historyTurns, 15)
        self.assertTrue(metrics.compactionTriggered)
        self.assertEqual([t["turnId"] for t in body["recentTurns"]], ["11", "12", "13", "14"])
        self.assertIn("older", body)
        for term in ("黑色", "token", "45000", '"quiet":false'):
            self.assertIn(term, text)
        for term in ("泄露", "正文", "pageSnapshot", "priceFen"):
            self.assertNotIn(term, ledger.model_dump_json())
        telemetry = Mock()
        record_health(metrics, telemetry)
        self.assertEqual(telemetry.observe_histogram.call_count, 6)
        with self.assertRaises(ValueError):
            build_context(page, ledger, "测试", policy=HarnessPolicy(context_token_budget=1))


def request(message, turn_id="turn", **page):
    return Turn(requestId="r", sessionId="session-a", turnId=turn_id, message=message,
                pageSnapshot={"category": "keyboard", **page})


class LoopTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        revision, items, cards = snapshot()
        self.catalog = CatalogQueryUseCase(revision, items)
        self.knowledge = Knowledge(cards)
        self.store = InMemoryRunStore()
        self.bus = InMemoryCancelBus()
        self.metrics = Mock()
        self.model = AsyncMock()
        self.orch = Orchestrator(self.catalog, self.knowledge, self.model, DispatchContext,
                                 run_store=self.store, cancel_bus=self.bus, telemetry=self.metrics)

    async def test_15_real_turns_and_restart_keep_exclusions_not_payloads(self):
        for i in range(15):
            turn_id = str(i) if i != 14 else "中" * 96
            r = request("不要黑色" if i == 0 else "预算改到500元", turn_id)
            run = self.orch.start(r)
            await run.task
            self.assertEqual(run.events[-1]["type"], "RUN_FINISHED", run.guard.diagnostics)
            self.assertLessEqual(run.health.promptTokens, 3500)
        self.assertEqual(run.health.historyTurns, 14)
        self.assertTrue(run.health.compactionTriggered)
        self.assertEqual(len(run.ledger.recentTurns), 5)
        self.assertNotIn("subtotalFen", run.ledger.model_dump_json())
        restarted = Orchestrator(self.catalog, self.knowledge, None, DispatchContext)
        resumed = restarted.start(request("预算改到450元", "16"), memory_ledger=run.ledger)
        await resumed.task
        self.assertTrue(resumed.blackboard.facts)
        self.assertTrue(all("黑" not in row["colorFamily"] for row in resumed.blackboard.facts.values()))

    async def test_replay_cannot_change_preview(self):
        r = request("使用预览")
        preview = PreviewHandover(criteriaRevision=0, criteria={"maxFen": 50000}, confirmed=True)
        run = self.orch.start(r, preview_handover=preview)
        await run.task
        self.assertIs(run, self.orch.start(r, preview_handover=preview.model_dump()))
        with self.assertRaises(ValueError):
            self.orch.start(r, preview_handover=preview.model_copy(update={"criteria": {}}))

    async def test_stale_target_cannot_confirm_hidden_version(self):
        proposal = create_confirmation("p", "select_version", {"versionId": "K03"},
                                       0, self.catalog.revision)
        run = self.orch.start(request("确认", visibleIds=["K01"]),
                              memory_ledger=MemoryLedger(pendingConfirmations=[proposal]))
        await run.task
        self.assertNotIn("confirmation.resolved", [e.get("name") for e in run.events])
        self.assertFalse(run.ledger.confirmedTradeoffs)
        self.model.assert_not_awaited()

    async def test_typed_provider_uses_single_guarded_synthesis(self):
        model = OpenAIChatModel(credential=OpenAICredential(api_key="local"),
                                model="offline", stream=False)
        orch = Orchestrator(self.catalog, self.knowledge, model, DispatchContext)
        call = ChatResponse(content=[], is_last=True)
        call.append_tool_call("query", "task_dispatch", json.dumps(dict(
            agent="QueryAgent", demands="选键盘", task={"criteriaDelta": {"maxFen": 50000}},
        )))
        done = ChatResponse([TextBlock(text="done")], is_last=True)
        rendered = ChatResponse([TextBlock(text="建议先比较 K01。")], is_last=True,
                                usage=ChatUsage(24, 10, 0.1, cache_input_tokens=6))
        provider = AsyncMock(side_effect=[call, done, rendered])
        with patch.object(OpenAIChatModel, "__call__", provider), patch.dict("os.environ", KEYMIND_SYNTHESIZER="1"):
            run = orch.start(request("挑两款适合我的键盘"))
            await run.task
        self.assertEqual([e["value"] for e in run.events if e.get("name") == "text.delta"], ["建议先比较 K01。"])
        self.assertEqual(provider.await_count, 3)
        self.assertEqual((run.health.outputTokens, run.health.cachedTokens), (10, 6))

    async def test_no_llm_for_help_preview_and_criteria_with_exclusions(self):
        ledger = MemoryLedger(rejectedVersionIds=["K01"])
        run = self.orch.start(request("你好"), memory_ledger=ledger.model_dump())
        await run.task
        self.assertEqual(run.events[-1]["type"], "RUN_FINISHED")
        for n, msg, handover in [
            ("2", "预算改到450元", None),
            ("3", "确认筛选", PreviewHandover(confirmed=True, criteriaRevision=0,
                                             criteria={"maxFen": 45000})),
        ]:
            run = self.orch.start(request(msg, n), preview_handover=handover)
            await run.task
            data, = [e["value"] for e in run.events if e.get("name") == "ui.patch"]
            self.assertEqual(data["criteria"]["maxFen"], 45000)
            self.assertNotIn("K01", run.guard.verified_version_ids)
            self.assertGreater(run.health.toolPayloadBytes, 0)
            health, = [e['value'] for e in run.events if e.get('name') == 'context.health']
            self.assertEqual(health, run.health.model_dump())
            self.assertEqual(self.store.list_events("session-a", n), run.events)
            self.assertTrue(self.store.get("session-a", n).finished)
        context_calls = [
            call for call in self.metrics.observe_histogram.call_args_list
            if call.args[0].startswith("context.")
        ]
        self.assertEqual(len(context_calls), 18)
        self.model.assert_not_awaited()
        self.assertIsNone(run.guard.session.state)

    async def test_zero_match_suggests_without_mutating(self):
        r = request("预算改到1元")
        run = self.orch.start(r)
        await run.task
        self.assertTrue(run.blackboard.relaxationOptions)
        text = "".join(e["value"] for e in run.events if e.get("name") == "text.delta")
        self.assertIn(run.blackboard.relaxationOptions[0].label, text)
        self.assertIsNone(r.pageSnapshot.criteria.maxFen)

    async def test_open_recommendation_asks_once_per_dimension(self):
        for i in range(2):
            run = self.orch.start(request("推荐一款键盘", str(i)))
            await run.task
            self.assertEqual(run.status, "clarify")
            self.assertEqual(sum(e.get("name") == "clarify" for e in run.events), 1)
        self.assertEqual(len(set(run.ledger.askedClarifications)), 2)

    async def test_offline_small_pool_recommends_without_asking_or_loading_agent(self):
        small = CatalogQueryUseCase("tiny", [self.catalog.by_id["K01"]])
        orch = Orchestrator(small, None, None, DispatchContext)
        run = orch.start(request("推荐一款键盘"))
        await run.task
        self.assertEqual(run.status, "ok")
        self.assertEqual(list(run.blackboard.facts), ["K01"])
        self.assertFalse(run.ledger.askedClarifications)
        other = orch.start(request("还可以做点什么呀", "2"))
        await other.task
        self.assertEqual(other.events[-1]["type"], "RUN_FINISHED")
        self.assertFalse(other.guard.calls)

    async def test_rejected_switch_after_restart_never_patches_the_page(self):
        p = create_confirmation("p1", "switch_tradeoff", {"versionId": "K03"},
                                0, self.catalog.revision)
        run = self.orch.start(request("不换"), memory_ledger=MemoryLedger(pendingConfirmations=[p]))
        await run.task
        self.assertEqual(run.ledger.declinedTradeoffs, ["p1"])
        self.assertEqual(run.ledger.pendingConfirmations[0].status, "rejected")
        self.assertFalse(run.guard.calls)
        self.assertNotIn("ui.patch", [e.get("name") for e in run.events])
        self.model.assert_not_awaited()

    async def test_confirmation_does_not_replay_client_cards(self):
        r = request("预算改到450元", visibleIds=["K01", "K02"],
                    criteria={"wireless": "must"})
        preview = PreviewHandover(confirmed=True, criteriaRevision=0,
                                  criteria={"maxFen": 45000, "layout": "65%"})
        run = self.orch.start(r, preview_handover=preview)
        await run.task
        pending, = run.ledger.pendingConfirmations
        self.assertEqual(pending.status, "pending")
        self.assertNotIn("priceFen", pending.payload)
        result = self.orch.start(request("确认", "yes", visibleIds=["K01", "K02"],
                                         criteria={"wireless": "must"}),
                                 proposal_id=pending.proposalId, payload_hash=pending.payloadHash)
        await result.task
        self.assertEqual(result.ledger.pendingConfirmations[0].status, "accepted")
        self.assertTrue(any(e.get("name") == "ui.patch" for e in result.events))
        self.model.assert_not_awaited()

    async def test_cancel_bus_and_shared_deadline(self):
        started = asyncio.Event()
        captured = []

        class Waiting(DispatchContext):
            def agent(self, *args):
                return None

            async def reply(self, *args):
                captured.append(self.deadline)
                started.set()
                await asyncio.sleep(30)

        orch = Orchestrator(self.catalog, self.knowledge, None, Waiting,
                            cancel_bus=self.bus, policy=HarnessPolicy(turn_timeout_s=3))
        run = orch.start(request("查款"))
        await asyncio.wait_for(started.wait(), 1)
        self.bus.publish_cancel("session-a", "turn")
        with self.assertRaises(asyncio.CancelledError):
            await run.task
        self.assertIs(run.deadline, captured[0])
        self.assertLessEqual(run.deadline.remaining(), 3)
        self.assertTrue(run.guard.cancelled)


class DagTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        rev, rows, cards = snapshot()
        self.catalog = CatalogQueryUseCase(rev, rows)
        self.knowledge = Knowledge(cards)
        self.guard = SequencingTracker(Session(), 0, 0, rev)
        self.page = Page(category="keyboard")
        self.events = []
        self.ctx = DispatchContext(None, self.guard, self.page, self.catalog, self.knowledge,
                                   lambda *e: self.events.append(e))

    async def test_terminal_model_middleware_uses_verified_selection_only(self):
        for name, output, expected in [
            ("catalog_search", dict(items=[{"versionId": "K01"}]), dict(versionIds=["K01"], refs=[])),
            ("compare_versions", dict(items=[{"versionId": "K02"}]), dict(versionIds=["K02"], refs=[])),
            ("knowledge_search", dict(refs=[{"sourceId": "s", "passageId": "p"}]),
             dict(versionIds=[], refs=[["s", "p"]])),
        ]:
            hook = VerifiedSelection(self.ctx, terminal=True)
            async def verified(**kw):
                yield chunk(output)
            provider = AsyncMock()
            tool = SimpleNamespace(name=name)
            rows = [r async for r in hook.on_tool_call(tool, {}, verified)]
            self.assertEqual(len(rows), 1)
            answer = await hook.on_model_call(None, {}, provider)
            provider.assert_not_awaited()
            self.assertEqual(json.loads(answer.content[0].text), expected)

    async def test_typed_comparison_can_still_request_alternative(self):
        self.ctx.page = Page(category="keyboard", visibleIds=["K01", "K02"])
        _, data = await QueryAgent(self.ctx).run(QueryTask(mode="compare", reason="再找备选"))
        self.assertNotIn(data["alternative"]["versionId"], self.ctx.page.visibleIds)
        self.assertEqual(self.guard.calls["find_alternative"], 1)

    async def test_independent_queries_overlap(self):
        self.ctx.emit = TurnDelivery(self.ctx, self.ctx.emit)
        query = QueryTask(criteriaDelta={"maxFen": 45000})
        rag = RagTask(questions=["试听音量和分贝"])
        dag = DispatchDAG(self.ctx)
        started = asyncio.Event()
        q_run, r_run = QueryAgent.run, RAGAgent.run

        async def pause(agent, task):
            await asyncio.wait_for(started.wait(), 2)
            return await q_run(agent, task)

        async def signal(agent, task):
            started.set()
            return await r_run(agent, task)

        with patch.object(QueryAgent, "run", pause), patch.object(RAGAgent, "run", signal):
            await dag.run(query, rag)
        self.assertFalse(self.guard.failed)
        self.assertTrue(self.ctx.blackboard.facts)
        self.assertTrue(self.ctx.blackboard.passages)

    async def test_dependent_rag_receives_only_verified_bindings(self):
        query = QueryTask(criteriaDelta={"maxFen": 45000})
        rag = RagTask(questions=["试听音量和分贝"], boundVersionIds=["K999999"],
                      boundAttributes={"K999999.quiet": "True"})
        r_run = RAGAgent.run
        self.ctx.emit = TurnDelivery(self.ctx, self.ctx.emit)
        bound = []
        async def capture(agent, task):
            bound.append(task)
            return await r_run(agent, task)
        with patch.object(RAGAgent, "run", capture):
            await DispatchDAG(self.ctx).run(query, rag, dependent=True)
        self.assertFalse(self.guard.failed)
        self.assertEqual(bound[0].boundVersionIds, list(self.ctx.blackboard.facts))
        self.assertTrue(bound[0].boundAttributes)
        self.assertNotIn("K999999", bound[0].model_dump_json())
        self.assertEqual(self.guard.calls["knowledge_search"], 1)

    async def test_simulated_query_task_calls_model_once_and_validates_extensions(self):
        self.ctx.guard = TurnGuard(Session(), 0, 0, self.catalog.revision)
        self.ctx.model = OpenAIChatModel(credential=OpenAICredential(api_key="local"),
                                         model="offline", stream=False)
        reply = ChatResponse(content=[], is_last=True)
        reply.append_tool_call("select", "catalog_search", json.dumps({
            "changes": {"maxFen": 45000}, "semanticQuery": "K03",
            "negativeExclusions": [{"field": "versionId", "value": "K01"}],
        }))
        with patch.object(OpenAIChatModel, "__call__", AsyncMock(return_value=reply)) as provider:
            _, data = await QueryAgent(self.ctx).run(QueryTask(reason="查 K03"))
            provider.assert_awaited_once()
        self.assertEqual([i["versionId"] for i in data["items"]], ["K03"])
        self.assertEqual(self.ctx.guard.calls["catalog_search"], 1)

    async def test_simulated_rag_task_stops_after_verified_tool(self):
        self.ctx.model = OpenAIChatModel(credential=OpenAICredential(api_key="local"),
                                         model="offline", stream=False)
        reply = ChatResponse(content=[], is_last=True)
        reply.append_tool_call("search", "knowledge_search", json.dumps({"question": "试听音量和分贝"}))
        with patch.object(OpenAIChatModel, "__call__", AsyncMock(return_value=reply)) as provider:
            _, data = await RAGAgent(self.ctx).run(RagTask(questions=["试听音量和分贝"]))
        provider.assert_awaited_once()
        self.assertTrue(data["refs"])
        for row in data["refs"]:
            self.assertIn((row["sourceId"], row["passageId"]), self.guard.verified_evidence_refs)

    async def test_short_tool_timeout_cancels_blocked_retrieval(self):
        stopped = asyncio.Event()
        async def slow(*args, **kwargs):
            try:
                await asyncio.sleep(3)
            finally:
                stopped.set()
        self.ctx.knowledge.retrieve = slow
        self.ctx.policy = HarnessPolicy(tool_timeout_s=0.02)
        with self.assertRaises(TimeoutError):
            await RAGAgent(self.ctx).run(RagTask(questions=["试听"]))
        self.assertTrue(stopped.is_set())
        self.assertFalse(self.guard.verified_evidence_refs)


class PreRouterTests(unittest.TestCase):
    def setUp(self):
        self.page = SimpleNamespace(category="keyboard", criteria=SearchCriteria(), locked=[])
        self.ledger = MemoryLedger(catalogRevision="r1")

    def route(self, text, preview=None, **kwargs):
        return pre_route(text, self.page, self.ledger, preview, criteria_revision=5, **kwargs)

    def test_strict_paths(self):
        for text in ("你好！", "你能做什么？", "help"):
            self.assertEqual(self.route(text).kind, "help")
        task = self.route("预算改到 450.09 元，必须无线，75% 配列，带旋钮").task
        self.assertEqual(task.criteriaDelta, dict(maxFen=45009, wireless="must", layout="75%", hasKnob=True))
        self.assertEqual(self.route("不要黑色").task.negativeExclusions[0].value, "黑色")
        for text in ("你好，解释无线", "预算改到450，解释试听音量", "500元左右", "确认", "450元吗？"):
            self.assertEqual(self.route(text).kind, "dag_agent")
        self.assertEqual(self.route("改成 75% 配列").task.criteriaDelta, {"layout": "75%"})
        self.assertEqual(self.route("不要数字区").task.criteriaDelta, {"numpad": False})
        self.assertTrue(is_open_recommendation("请帮我推荐一款键盘"))
        self.assertFalse(is_open_recommendation("推荐450以内的，解释第一款的试听音量"))
        self.page.criteria = SearchCriteria(minFen=10000)
        self.assertEqual(self.route("预算改到450").task.criteriaDelta, {"minFen": 45000})
        self.page.criteria = SearchCriteria(minFen=10000, maxFen=50000)
        self.assertEqual(self.route("改到450").kind, "dag_agent")

    def test_preview_and_locks(self):
        self.page.locked = ["maxFen"]
        preview = PreviewHandover(criteriaRevision=5, criteria=dict(maxFen=50000, quiet=False), confirmed=True)
        self.assertEqual(self.route("按预览查", preview).task.criteriaDelta, {"quiet": False})
        self.assertEqual(pre_route("确认", self.page, self.ledger, preview).kind, "query")
        for change in (dict(confirmed=False), dict(criteriaRevision=4), dict(criteria={"bad": 1})):
            self.assertEqual(self.route("按预览查", preview.model_copy(update=change)).kind, "dag_agent")

    def test_full_handover_resets_and_preserves_locks(self):
        self.page.criteria = SearchCriteria(colors=["黑色"], maxFen=50000, quiet=True)
        self.page.locked = ["quiet"]
        preview = PreviewHandover(criteriaRevision=5, criteria=asdict(SearchCriteria()), confirmed=True)
        for message in ("确认筛选", "确认"):
            task = self.route(message, preview).task
            self.assertEqual(merge_criteria(self.page, task.criteriaDelta), SearchCriteria(quiet=True))
        self.assertEqual(self.route("确认筛选", preview.model_copy(update={"criteriaRevision": 4})).kind,
                         "dag_agent")

    def test_confirmations_unique_current_bound_to_payload(self):
        p = create_confirmation("p1", "switch_tradeoff", {"versionId": "K01"}, 5, "r1")
        p2 = create_confirmation("p2", "select_version", {"versionId": "K02"}, 5, "r1")
        self.ledger = MemoryLedger(pendingConfirmations=[p, p2], catalogRevision="r1")
        self.assertEqual(self.route("确认").kind, "dag_agent")
        self.assertEqual(self.route("接受 p1").confirmation.status, "accepted")
        self.assertEqual(self.route("拒绝", proposal_id="p2").confirmation.status, "rejected")
        self.assertEqual(self.route("拒绝 p2", payload_hash="wrong").kind, "dag_agent")
        self.assertEqual(self.route("同意 p3").kind, "dag_agent")
        self.ledger = MemoryLedger(pendingConfirmations=[p], catalogRevision="r1")
        self.assertEqual(self.route("确认").confirmation.status, "accepted")
        self.assertEqual(self.route("确认", catalog_revision="r2").kind, "dag_agent")
        self.assertEqual(self.route("同意换轴").confirmation.status, "accepted")
        self.assertEqual(self.route("同意换轴 p2").kind, "dag_agent")
        self.assertEqual(expire_stale_confirmations(self.ledger, 6, "r1").pendingConfirmations[0].status, "expired")
        changed = p.model_copy(update={"payload": {"versionId": "K02"}})
        self.assertEqual(resolve_confirmation(changed, True, 5, "r1").status, "expired")
        self.assertEqual(p.status, "pending")


class FunnelTests(unittest.TestCase):
    def test_funnel_stage(self):
        stage = "DISCOVERING"
        for trigger, expected in zip(("has_criteria", "comparing", "tradeoff", "decided"),
                                     ("NARROWING", "COMPARING", "RESOLVING_TRADEOFF", "DECIDED")):
            stage = advance_stage(stage, **{trigger: True})
            self.assertEqual(stage, expected)
            self.assertEqual(advance_stage(stage), expected)

    def test_best_split_and_unknowns(self):
        rows = [dict(priceFen=45000, layout="75%" if i < 30 else "65%", wireless=i < 10,
                     quiet=None, switchType="linear") for i in range(60)]
        choose = choose_best_clarification
        self.assertEqual(choose(rows, SearchCriteria(), []), "layout")
        self.assertEqual(choose(rows, SearchCriteria(), ["layout"]), "wireless")
        self.assertIsNone(choose(rows, SearchCriteria(wireless="must"), ["layout"]))
        self.assertIsNone(choose(rows[:50], SearchCriteria(), []))
        priced = [dict(priceFen=i * 1000) for i in range(60)]
        self.assertEqual(choose(priced, {}, []), "budget")
        self.assertIsNone(choose(priced, {"minFen": 0}, []))
        self.assertIsNone(choose(priced, {}, ["maxFen"]))

    def test_arbitration_is_idempotent(self):
        board = TurnBlackboard()
        notes = {"soundImpression": [{"text": "听起来很小声"}]}
        board.add_fact(dict(versionId="K01", dba=None, narratives=notes))
        board.add_fact(dict(versionId="K02", dba=32.5, narratives=notes))
        arbitrate_blackboard(board)
        arbitrate_blackboard(board)
        self.assertEqual([item.subject for item in board.conflicts], ["K01"])
        self.assertIn("社区听感不能代替实测分贝", board.conflicts[0].resolution)


class CounterfactualTests(unittest.IsolatedAsyncioTestCase):
    async def test_budget_steps_and_exclusions_are_read_only(self):
        versions = [Version(str(i), "keyboard", "测试", (OfficialOffer("website", price),), quiet=True)
                    for i, price in enumerate([52000, 58000, 68000, 70000])]
        catalog = CatalogQueryUseCase("r", versions)
        c = SearchCriteria(maxFen=50000, quiet=True)
        options = await probe_relaxations(catalog, "keyboard", c, excluded_ids=["3"])
        self.assertEqual([item.matchCount for item in options], [3, 2, 1])
        self.assertEqual({item.relaxedCriteria["maxFen"] for item in options}, {None, 55000, 60000})
        self.assertEqual(c, SearchCriteria(maxFen=50000, quiet=True))
        self.assertFalse(await probe_relaxations(catalog, "keyboard", c, total=1))
        self.assertFalse(await probe_relaxations(catalog, "keyboard", c, locked=["maxFen"]))
        with self.assertRaises(TimeoutError):
            await probe_relaxations(catalog, "keyboard", c, deadline=TurnDeadline.from_budget(0))
        with self.assertRaises(asyncio.CancelledError):
            await probe_relaxations(catalog, "keyboard", c, cancelled=lambda: True)


class GroundingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.board = TurnBlackboard()
        self.board.add_fact(dict(
            versionId="K01", subtotalFen=34990, condition="30cm", dba=39.5,
            narratives={"pros": [{"text": "触底柔和"}]}, longTailSpecs=["噪声" * 5000],
        ))
        self.board.add_fact(dict(versionId="KM0001__红轴_012345abcdef", subtotalFen=24990,
                                 condition="30cm", dba=35))
        self.board.add_passage(dict(sourceId="s1", passageId="p2", summary="说明"))

    def test_every_anchor_and_only_comparable_differences(self):
        valid = "K01 ¥349.90、39.5 dBA，KM0001__红轴_012345abcdef便宜100元，低4.5 dBA [s1/p2]"
        self.assertTrue(verify_grounded_text(valid, self.board))
        for forged in ("K99", "KM0001__红轴_012345abcdee", "￥1,349.90", "9元",
                       "349.901元", "99dBA", "[s2/p2]", "[s1/p1]"):
            with self.subTest(forged=forged):
                self.assertFalse(verify_grounded_text(valid + "，" + forged, self.board))
        self.board.add_fact(dict(versionId="K02", condition="80cm", dba=31))
        self.assertFalse(verify_grounded_text("K01 比 K02 高 8.5 dBA", self.board))

    def test_empty_and_conflict_enrich_verified_summary(self):
        guard = SequencingTracker(Session(), 0, 0, "rev")
        board = TurnBlackboard()
        board.relaxationOptions.append(RelaxationOption(
            dimension="layout", label="不限配列", relaxedCriteria={}, matchCount=5,
            deltaSummary="取消配列限制",
        ))
        board.add_conflict(BlackboardConflict(
            kind="sound", subject="K01", detail="缺少测量", resolution="社区听感不能代替实测分贝",
        ))
        delivery = dict(items=[], status="empty", catalogRevision="rev",
                        difference={"dba": None, "priceFen": None})
        text = summarize(guard, delivery, None, board)
        self.assertIn("不限配列", text)
        self.assertIn("5", text)
        self.assertIn("社区听感不能代替实测分贝", text)

    async def test_synthesis_pass_and_deterministic_fallback(self):
        valid = "K01 实测 39.5 dBA，参考价 349.90 元 [s1/p2]"
        model = AsyncMock(side_effect=[valid, "K01 仅需1元 [s1/p2]", " ", RuntimeError()])
        synth = GroundedSynthesizer(model)
        deadline = TurnDeadline.from_budget(5)
        with patch.dict("os.environ", KEYMIND_SYNTHESIZER="1"):
            for expected in (valid, "原结论", "原结论", "原结论"):
                self.assertEqual(await synth.synthesize(self.board, "原结论", deadline), expected)
        prompt = model.await_args.args[0]
        self.assertIn("触底柔和", prompt)
        self.assertIn("说明", prompt)
        self.assertNotIn("噪声", prompt)
        with patch.dict("os.environ", KEYMIND_SYNTHESIZER="0"):
            self.assertEqual(await synth.synthesize(self.board, "原结论", deadline), "原结论")
        self.assertEqual(model.await_count, 4)

    async def test_synthesis_deadline_and_cancellation(self):
        async def slow(prompt):
            await asyncio.sleep(5)
        with patch.dict("os.environ", KEYMIND_SYNTHESIZER="1"):
            result = await asyncio.wait_for(GroundedSynthesizer(slow).synthesize(
                self.board, "原结论", TurnDeadline.from_budget(.1, safety_margin_s=.04)
            ), 1)
            self.assertEqual(result, "原结论")
            cancelled = AsyncMock(side_effect=asyncio.CancelledError)
            with self.assertRaises(asyncio.CancelledError):
                await GroundedSynthesizer(cancelled).synthesize(
                    self.board, "原结论", TurnDeadline.from_budget(3)
                )


class AnchorBounds(unittest.TestCase):
    def test_do_not_attribute_another_products_price_or_level(self):
        board = TurnBlackboard()
        board.add_fact(dict(versionId="K01", subtotalFen=29900, dba=38.0))
        board.add_fact(dict(versionId="K02", subtotalFen=39900, dba=46.0))
        self.assertTrue(verify_grounded_text("K01 299元，K02 399元，价差 100 元。", board))
        self.assertFalse(verify_grounded_text("K01 399元，K02 299元。", board))
        self.assertFalse(verify_grounded_text("K02 实测 38 dBA。", board))
    def test_knowledge_quantities_need_matching_citation(self):
        board = TurnBlackboard()
        board.add_passage(dict(sourceId="s1", passageId="p1", summary="测量样例为 40.5 dBA。"))
        board.add_passage(dict(sourceId="s1", passageId="p2", summary="无关联。"))
        self.assertTrue(verify_grounded_text("样例为 40.5 dBA [s1/p1]", board))
        self.assertFalse(verify_grounded_text("样例为 40.5 dBA [s1/p2]", board))

    def test_invalid_money_and_noise(self):
        board = TurnBlackboard()
        board.add_fact(dict(versionId="K01", subtotalFen=100, dba=39.5))
        for forged in ("−1元", ".99元", ".5dBA", "V_FAKE", "¥1,999元"):
            with self.subTest(forged=forged):
                self.assertFalse(verify_grounded_text("K01 " + forged, board))


class V3AsyncTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source = folder / "products"
        source.mkdir()
        self.db = folder / "catalog.db"
        data = product(block("红轴", spec("价格", "299元", sound_impression="麻将音" * 800)),
                       block("绿轴", spec("重量", "900g")))
        (source / "one.json").write_text(json.dumps(data), encoding="utf-8")
        build_catalog(source, self.db)
        self.catalog = CatalogV3UseCase(self.db)

    def test_rerank_doc_reserves_sound_pro_and_con(self):
        head = "keyboard 示例 K75 红轴"
        specs = [f"参数{i} (spec_{i}): {i}g" for i in range(24)]
        tail = "[pros]\n做工扎实" + "好" * 3000 + "\n[cons]\n略重\n[sound_impression]\n麻将音"

        doc = recall.build_compact_rerank_doc("\n".join([head, *specs, "价格 (price_fen): "]), tail)
        self.assertLessEqual(len(doc), 350)
        for term in (head, "参数23:23g", "做工扎实", "略重", "麻将音"):
            self.assertIn(term, doc)
        self.assertNotIn("价格", doc)

    async def test_native_recall_keeps_full_evidence_and_skips_portal(self):
        docs = []
        loop = asyncio.get_running_loop()

        async def encode(texts):
            self.assertIs(asyncio.get_running_loop(), loop)
            return [[1.0, 0.0] for _ in texts]

        async def rank(query, documents, size):
            docs.extend(documents)
            return list(range(size))

        catalog = CatalogV3UseCase(self.db, embeddings=SimpleNamespace(encode=encode),
                                   reranker=SimpleNamespace(rank=rank))
        with patch("backend.infrastructure.catalog_v3_adapter.start_blocking_portal",
                   side_effect=AssertionError):
            cards = await catalog.abrowse("keyboard", SearchCriteria(), query="麻将音")
            self.assertTrue(docs)
            self.assertLessEqual(max(map(len, docs)), 350)
            self.assertGreater(len(cards["items"][0]["narratives"]["soundImpression"][0]["text"]), 350)
            docs.clear()
            self.assertEqual(catalog.count_matches("keyboard", SearchCriteria(), query="麻将音"), 1)
            self.assertFalse(docs)

    async def test_strict_recommendation_and_readonly_probes(self):
        criteria = SearchCriteria(maxFen=30000)
        self.assertEqual(await self.catalog.abrowse("keyboard", criteria),
                         self.catalog.browse("keyboard", criteria))
        result = await self.catalog.arecommend("keyboard", criteria)
        self.assertEqual(result, self.catalog.recommend("keyboard", criteria))
        self.assertEqual(result["total"], 1)
        version = result["items"][0]["versionId"]
        self.assertEqual(self.catalog.candidates("keyboard", criteria)[0]["versionId"], version)
        self.assertEqual(self.catalog.count_matches("keyboard", criteria, excluded_ids=[version]), 0)
        other = await self.catalog.arecommend("keyboard", criteria, excluded_ids=[version])
        self.assertEqual(other["total"], 0)

    async def test_sqlite_progress_interrupt_and_expiration(self):
        loop_thread = get_ident()

        def cancelled():
            return get_ident() != loop_thread

        with self.assertRaises(asyncio.CancelledError) as raised:
            await self.catalog.arecall(recall.QueryPlan("", "keyboard", {"layout_pct": 75}),
                                       top_k=3, cancelled=cancelled)
        self.assertEqual(raised.exception.__cause__.sqlite_errorcode, sqlite3.SQLITE_INTERRUPT)
        with self.assertRaises(TimeoutError):
            await self.catalog.abrowse("keyboard", SearchCriteria(), deadline=TurnDeadline.from_budget(0))
        self.assertEqual((await self.catalog.abrowse("keyboard", SearchCriteria()))["total"], 2)

    async def test_prefilter_negatives_before_scoring(self):
        docs = []
        async def encode(texts):
            docs.extend(texts)
            return [[1., 0.] for _ in texts]
        catalog = CatalogV3UseCase(self.db, embeddings=SimpleNamespace(encode=encode))
        red = next(k for k, v in catalog.by_id.items() if "红轴" in v.name)
        output = await catalog.abrowse("keyboard", SearchCriteria(), query="麻将音", excluded_ids=[red])
        self.assertEqual(output["total"], 1)
        self.assertTrue(docs)
        self.assertFalse(any("红轴" in item for item in docs))

    async def test_omit_unpriced_versions_from_formal_results_and_probes(self):
        criteria = SearchCriteria()
        self.assertEqual((await self.catalog.abrowse("keyboard", criteria))["total"], 2)
        self.assertEqual((await self.catalog.arecommend("keyboard", criteria))["total"], 1)
        self.assertEqual(self.catalog.recommend("keyboard", criteria)["total"], 1)
        self.assertEqual(self.catalog.count_matches("keyboard", criteria), 1)
        self.assertEqual(self.catalog.count_matches("keyboard", SearchCriteria(material="PBT")), 0)
