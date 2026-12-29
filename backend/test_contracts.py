"""Wave 0 离线契约测试，不需要模型、Redis、数据库或遥测服务。"""

import json
import unittest
from dataclasses import asdict, fields
from datetime import date
from typing import get_args
from unittest.mock import Mock, patch

from pydantic import TypeAdapter, ValidationError

from backend.domain import ports
from backend.domain.catalog import SearchCriteria
from backend.domain.contracts import (
    AgentTraceStep,
    BlackboardConflict,
    ContextHealthMetrics,
    EvalFailureCategory,
    FunnelStage,
    HarnessPolicy,
    MemoryLedger,
    MemoryTurnSummary,
    NegativeExclusion,
    PendingConfirmation,
    PreviewHandover,
    QueryTask,
    RagTask,
    RelaxationOption,
    TaskContract,
    TurnBlackboard,
    TurnDeadline,
    compute_payload_hash,
)
from backend.infrastructure.semantic_schema import (
    SCHEMA_REGISTRY,
    V3_KEYBOARD_FIELDS,
    all_field_names,
    export_criteria_tool_schema,
    from_wire,
)


class PolicyTests(unittest.TestCase):
    def test_roles_and_limits(self):
        policy = HarnessPolicy.default()
        self.assertEqual(policy.allowed_tools, {
            "MainAgent": {"task_dispatch", "show_clarification", "propose_ui_action"},
            "QueryAgent": {"catalog_search", "get_versions", "compare_versions", "find_alternative"},
            "RAGAgent": {"knowledge_search", "read_knowledge_evidence"},
            "SemanticPreviewer": set(),
        })
        self.assertEqual(policy.forbidden_arg_keys, {
            "handpickedSlots", "confirmed", "override", "switchToOrdinary",
        })
        self.assertEqual(policy.max_iters, {"MainAgent": 10, "QueryAgent": 6, "RAGAgent": 4})
        self.assertEqual((policy.max_total_calls, policy.max_dispatch_calls), (18, 4))
        self.assertEqual(
            (policy.turn_timeout_s, policy.dispatch_timeout_s, policy.tool_timeout_s),
            (50.0, 32.0, 6.0),
        )
        self.assertEqual(
            (policy.preview_provisional_timeout_s, policy.preview_final_timeout_s), (2.5, 5.0)
        )
        self.assertEqual((policy.circuit_failure_threshold, policy.circuit_cooldown_s), (3, 15.0))
        self.assertEqual(policy.context_token_budget, 3500)
        self.assertEqual((policy.daily_token_limit, policy.daily_cost_rmb_limit), (2_000_000, 50.0))
        self.assertEqual(HarnessPolicy.model_validate_json(policy.model_dump_json()), policy)

    def test_policy_is_immutable_and_finite(self):
        policy = HarnessPolicy.default()
        with self.assertRaises(ValidationError):
            policy.max_total_calls = 1
        with self.assertRaises(TypeError):
            policy.allowed_tools["MainAgent"] = frozenset({"catalog_search"})
        with self.assertRaises(TypeError):
            policy.max_iters.clear()
        for args in ({"max_total_calls": 0}, {"tool_timeout_s": float("inf")},
                     {"max_iters": {"MainAgent": -1}}, {"override": True}):
            with self.subTest(args=args), self.assertRaises(ValidationError):
                HarnessPolicy(**args)

    def test_eval_and_funnel_vocabulary(self):
        self.assertEqual([str(c) for c in EvalFailureCategory], [
            "L1_ASR_ERROR", "L2_INTENT_OR_ROUTE", "L3_RETRIEVAL_MISS",
            "L4_KNOWLEDGE_GAP", "L5_HARNESS_REJECT", "L6_SYNTHESIS_DRIFT",
        ])
        self.assertEqual(get_args(FunnelStage), (
            "DISCOVERING", "NARROWING", "COMPARING", "RESOLVING_TRADEOFF", "DECIDED",
        ))

    def test_deadline_consumes_shared_budget(self):
        with patch("backend.domain.contracts.time.monotonic", side_effect=[10, 11, 14, 15]):
            deadline = TurnDeadline.from_budget(5)
            self.assertEqual((deadline.created_monotonic, deadline.deadline_monotonic), (10, 15))
            self.assertEqual(deadline.remaining(), 4)
            self.assertAlmostEqual(deadline.child_timeout(6), 0.85)
            self.assertTrue(deadline.is_expired())
        self.assertEqual(deadline.child_timeout(2, now=10), 2)
        self.assertEqual(deadline.child_timeout(2, now=14.95), 0.05)
        self.assertEqual(deadline.child_timeout(0.01, now=14.95), 0.01)
        self.assertFalse(deadline.is_expired(now=14.99))

    def test_deadline_clamps_and_rejects_expired_work(self):
        deadline = TurnDeadline(0, 1, safety_margin_s=0.25)
        self.assertEqual(deadline.child_timeout(2, now=0), 0.75)
        for now in (1, 10):
            with self.subTest(now=now):
                self.assertEqual(deadline.remaining(now), 0)
                self.assertTrue(deadline.is_expired(now))
                with self.assertRaises(TimeoutError):
                    deadline.child_timeout(1, now)
        with self.assertRaises(ValueError):
            TurnDeadline.from_budget(1, -1)


class MemoryTests(unittest.TestCase):
    def test_confirmation_canonical_utf8_hash(self):
        payload = {"ids": ["A", "B"], "a": {"id": 1, "b": "白色"}}
        digest = compute_payload_hash(payload)
        self.assertEqual(digest, "7fc56fdf6c018923")
        self.assertEqual(digest, PendingConfirmation.compute_payload_hash(
            {"a": {"b": "白色", "id": 1}, "ids": ["A", "B"]}
        ))
        self.assertNotEqual(digest, compute_payload_hash({**payload, "ids": ["B", "A"]}))
        with self.assertRaises(ValueError):
            compute_payload_hash({"bad": float("nan")})
        proposal = PendingConfirmation(
            proposalId="p", kind="replace_handpicked", expiresAtRevision=2,
            catalogRevision="cat", payloadHash=digest, payload=payload,
        )
        payload["ids"].clear()
        self.assertEqual(proposal.status, "pending")
        self.assertEqual(compute_payload_hash(proposal.payload), digest)
        with self.assertRaises(TypeError):
            proposal.payload["ids"].append("C")
        with self.assertRaises(ValidationError):
            PendingConfirmation(**{**proposal.model_dump(), "kind": "override"})

    def test_ledger_rehydrates_nested_contracts(self):
        empty = MemoryLedger()
        self.assertEqual((empty.schemaVersion, empty.funnelStage), (1, "DISCOVERING"))
        ledger = MemoryLedger(
            catalogRevision="r3", funnelStage="RESOLVING_TRADEOFF",
            rejectedVersionIds=["v1"], declinedTradeoffs=["a"], confirmedTradeoffs=["b"],
            askedClarifications=["预算"], staleVersionIds=["v0"], stalePassageIds=["old"],
            negativeExclusions=[{"field": "color", "value": "白色"}],
            pendingConfirmations=[{
                "proposalId": "p", "kind": "switch_tradeoff", "expiresAtRevision": 2,
                "catalogRevision": "r3", "payloadHash": compute_payload_hash({}),
            }],
            recentTurns=[{
                "turnId": "t", "intent": "query", "resolvedVersionIds": ["v2"],
                "criteriaDiff": {"maxFen": 45000}, "citedPassageIds": ["p"], "summary": "改预算",
            }],
        )
        wire = ledger.model_dump_json()
        self.assertEqual(ledger.serialized_bytes(), len(wire.encode("utf-8")))
        restored = MemoryLedger.model_validate_json(wire)
        self.assertEqual(restored, ledger)
        self.assertIsInstance(restored.negativeExclusions[0], NegativeExclusion)
        self.assertEqual(restored.pendingConfirmations[0].payload, {})
        self.assertEqual(restored.recentTurns[0].criteriaDiff["maxFen"], 45000)
        with self.assertRaises(TypeError):
            restored.negativeExclusions.clear()
        with self.assertRaises(ValidationError):
            MemoryLedger(funnelStage="UNKNOWN")

    def test_turn_count_and_character_limits(self):
        turn = MemoryTurnSummary(turnId="t", intent="search", summary="静" * 240)
        with self.assertRaises(ValidationError):
            MemoryTurnSummary(turnId="t", intent="search", summary=turn.summary + "音")
        with self.assertRaises(ValidationError):
            MemoryLedger(recentTurns=[turn] * 7)
        ledger = MemoryLedger()
        for i in range(8):
            ledger = ledger.compact(MemoryTurnSummary(turnId=str(i), intent="q", summary=""))
        self.assertEqual([t.turnId for t in ledger.recentTurns], list("234567"))

    def test_history_cannot_rehydrate_invalid_money(self):
        with self.assertRaises(ValidationError):
            MemoryLedger(recentTurns=[{
                "turnId": "1", "intent": "q", "summary": "", "criteriaDiff": {"maxFen": False},
            }])

    def test_exact_utf8_byte_limit_and_oversized_state(self):
        available = 8192 - MemoryLedger().serialized_bytes()
        revision = "键" * (available // 3) + "x" * (available % 3)
        ledger = MemoryLedger(catalogRevision=revision)
        self.assertEqual(ledger.serialized_bytes(), 8192)
        with self.assertRaises(ValidationError):
            MemoryLedger(catalogRevision=revision + "a")
        # 即使一轮也放不下，仍保留全部非摘要状态。
        turn = MemoryTurnSummary(turnId="t", intent="q", summary="摘要")
        self.assertEqual(ledger.compact(turn), ledger)

    def test_compact_drops_oldest_first_without_mutating_source(self):
        ledger = MemoryLedger(askedClarifications=["保留"], rejectedVersionIds=["v"])
        for i in range(5):
            turn = MemoryTurnSummary(
                turnId=str(i), intent="q", summary="键" * 240, criteriaDiff={"k": "好" * 800}
            )
            previous = ledger
            ledger = ledger.compact(turn)
        self.assertLessEqual(ledger.serialized_bytes(), 8192)
        self.assertEqual([t.turnId for t in ledger.recentTurns], ["3", "4"])
        self.assertEqual([t.turnId for t in previous.recentTurns], ["2", "3"])
        self.assertEqual(ledger.rejectedVersionIds, ["v"])
        self.assertEqual(ledger.askedClarifications, ["保留"])
        self.assertEqual(ledger.compact(), ledger)


class HandoffTests(unittest.TestCase):
    def test_task_union_and_strict_fields(self):
        adapter = TypeAdapter(TaskContract)
        query = QueryTask(
            criteriaDelta={"maxFen": 45000, "quiet": None}, semanticQuery="静音",
            mode="counterfactual", excludeIds=["A"], reason="找备选",
            negativeExclusions=[{"field": "caseMaterial", "value": "wood", "reason": "不要木壳"}],
        )
        rag = RagTask(
            questions=["什么是 Gasket"], boundVersionIds=["B"],
            boundAttributes={"mountStructure": "gasket"}, categoryHint="keyboard",
        )
        for task in (query, rag):
            self.assertEqual(adapter.validate_json(task.model_dump_json()), task)
        self.assertEqual(QueryTask().mode, "search")
        for invalid in ({"mode": "write"}, {"questions": []}, {"confirmed": True},
                        {"questions": ["q"], "criteriaDelta": {}},
                        {"negativeExclusions": [{"field": "quiet", "value": "false"}]}):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                adapter.validate_python(invalid)

    def test_preview_is_unconfirmed_and_amounts_are_integer_fen(self):
        preview = PreviewHandover(criteriaRevision=1, criteria={"minFen": 0})
        self.assertFalse(preview.confirmed)
        self.assertEqual((preview.transcript, preview.inferredFields), ("", []))
        for invalid in (False, 1.5, "100", -1):
            with self.subTest(value=invalid), self.assertRaises(ValidationError):
                QueryTask(criteriaDelta={"minFen": invalid})
        with self.assertRaises(ValidationError):
            PreviewHandover(criteriaRevision=0, criteria={"maxFen": 450.0})
        with self.assertRaises(ValidationError):
            PreviewHandover(criteriaRevision=1, criteria={}, confirmed="false")

    def test_blackboard_append_only_identity_and_snapshot_isolation(self):
        board = TurnBlackboard()
        fact = {"versionId": "v", "priceFen": 100, "tags": ["原始"]}
        board.add_fact(fact)
        fact["tags"].clear()
        board.add_fact({"versionId": "v", "priceFen": 999})
        self.assertTrue(board.has_version("v"))
        self.assertFalse(TurnBlackboard().has_version("v"))
        self.assertEqual(board.facts["v"]["priceFen"], 100)
        with self.assertRaises(TypeError):
            board.facts["v"]["priceFen"] = 1
        for source in ("a", "b", "a"):
            board.add_passage({"sourceId": source, "passageId": "p", "claimIds": ["c"]})
        self.assertTrue(board.has_passage("a", "p"))
        self.assertFalse(board.has_passage("c", "p"))
        self.assertEqual(set(board.passages), {("a", "p"), ("b", "p")})
        board.add_conflict(BlackboardConflict(
            kind="price", subject="v", detail="价格不同", resolution="保留目录价",
        ))
        board.proposals.append({"proposalId": "a"})
        board.relaxationOptions.append(RelaxationOption(
            dimension="layout", label="取消配列", relaxedCriteria={"layout": None},
            matchCount=4, deltaSummary="多四款",
        ))
        snap = board.snapshot()
        self.assertEqual(json.loads(json.dumps(snap)), snap)
        self.assertEqual(snap["conflicts"][0]["subject"], "v")
        self.assertEqual(snap["relaxationOptions"][0]["matchCount"], 4)
        snap["facts"]["v"]["tags"].clear()
        snap["passages"][0]["claimIds"].clear()
        snap["proposals"][0]["proposalId"] = "b"
        self.assertEqual(board.facts["v"]["tags"], ["原始"])
        self.assertEqual(board.passages["a", "p"]["claimIds"], ["c"])
        self.assertEqual(board.proposals[0]["proposalId"], "a")
        with self.assertRaises(TypeError):
            board.proposals.pop()

    def test_blackboard_rejects_unbound_evidence(self):
        board = TurnBlackboard()
        with self.assertRaises(ValueError):
            board.add_fact({"priceFen": 100})
        with self.assertRaises(ValueError):
            board.add_fact({"versionId": "v", "subtotalFen": True})
        with self.assertRaises(ValueError):
            board.add_passage({"sourceId": "s", "passageId": ""})
        self.assertFalse(board.facts or board.passages)

    def test_all_append_paths_validate_before_writing(self):
        board = TurnBlackboard()
        with self.assertRaises(ValidationError):
            board.relaxationOptions.append({"matchCount": -1})
        with self.assertRaises(ValidationError):
            board.proposals.extend([{"proposalId": "p"}, {"bad": {1, 2}}])
        with self.assertRaises(ValidationError):
            board.add_fact({"versionId": "v", "dba": float("nan")})
        self.assertEqual(board.snapshot(), TurnBlackboard().snapshot())

    def test_context_and_trace_fields(self):
        metrics = ContextHealthMetrics(
            promptTokens=50, cachedTokens=4, outputTokens=10, historyTurns=3,
            compactionTriggered=False, toolPayloadBytes=140,
        )
        step = AgentTraceStep(stepId="1", name="查询", status="degraded", durationMs=0.5)
        self.assertEqual((step.detail, step.evidenceIds), ("", []))
        with self.assertRaises(ValidationError):
            AgentTraceStep(**{**step.model_dump(), "status": "ok"})
        with self.assertRaises(ValidationError):
            ContextHealthMetrics(**{**metrics.model_dump(), "cachedTokens": -1})


class PortTests(unittest.TestCase):
    def test_defaults_implement_all_protocols(self):
        for protocol, implementation in (
            (ports.RunStore, ports.InMemoryRunStore),
            (ports.TicketStore, ports.InMemoryTicketStore),
            (ports.CancelBus, ports.InMemoryCancelBus),
            (ports.RateLimiter, ports.InMemoryRateLimiter),
            (ports.CostBreaker, ports.InMemoryCostBreaker),
            (ports.TelemetrySink, ports.NoOpTelemetrySink),
            (ports.AsyncQueue, ports.InMemoryAsyncQueue),
        ):
            with self.subTest(port=protocol.__name__):
                self.assertIsInstance(implementation(), protocol)

    def test_run_snapshots_and_cursor_are_isolated(self):
        store = ports.InMemoryRunStore()
        self.assertIsNone(store.get("s", "t"))
        record = ports.RunRecord("s", "t", created_at=1)
        store.put(record)
        store.put(ports.RunRecord("other", "t"))
        event = {"type": "CUSTOM", "value": ["v"]}
        cursor = store.append_event("s", "t", event)
        event["value"].clear()
        self.assertEqual(cursor, 1)
        end = {"type": "RUN_FINISHED"}
        self.assertEqual(store.append_event("s", "t", end), 2)
        self.assertEqual(store.list_events("s", "t", cursor), [end])
        self.assertEqual(store.list_events("s", "t", 2), [])
        self.assertEqual(store.list_events("other", "t", 0), [])
        self.assertEqual(record.events, [])
        saved = store.get("s", "t")
        self.assertEqual(json.loads(json.dumps(asdict(saved)))["turn_id"], "t")
        saved.events.clear()
        store.list_events("s", "t")[0]["value"].clear()
        self.assertEqual(store.get("s", "t").events[0]["value"], ["v"])
        with self.assertRaises(ValueError):
            store.list_events("s", "t", -1)

    def test_run_expiration_keeps_running_and_recent_runs(self):
        store = ports.InMemoryRunStore()
        store.put(ports.RunRecord("s", "1", created_at=0, finished=True))
        store.put(ports.RunRecord("s", "2", created_at=5, finished=True))
        store.put(ports.RunRecord("other", "1", created_at=0))
        self.assertEqual(store.count(), 3)
        self.assertEqual(store.delete_expired(ttl_s=10, now=10), 1)
        self.assertIsNone(store.get("s", "1"))
        self.assertEqual(store.active_sessions(), {"s", "other"})
        self.assertEqual(store.delete_expired(ttl_s=10, now=16), 1)
        self.assertEqual(store.active_sessions(), {"other"})
        self.assertEqual(store.count(), 1)

    def test_ticket_hard_cap_and_single_use(self):
        store = ports.InMemoryTicketStore()
        tickets = [store.issue() for _ in range(201)]
        self.assertFalse(store.consume(tickets[0]))
        self.assertTrue(store.consume(tickets[1]))
        self.assertFalse(store.consume(tickets[1]))
        last = store.issue(max_size=1)
        self.assertFalse(any(store.consume(ticket) for ticket in tickets))
        self.assertTrue(store.consume(last))
        with self.assertRaises(ValueError):
            store.issue(max_size=0)

    def test_ticket_expiry_before_capacity_eviction(self):
        clock = Mock(return_value=0.0)
        store = ports.InMemoryTicketStore(clock=clock)
        first = store.issue()
        short = store.issue(ttl_s=2)
        clock.return_value = 2
        fresh = store.issue(max_size=2)
        self.assertFalse(store.consume(short))
        self.assertTrue(store.consume(first))
        clock.return_value = 32
        self.assertFalse(store.consume(fresh))

    def test_cancel_is_scoped_idempotent_and_replayed_to_late_subscribers(self):
        clock = Mock(return_value=0)
        bus = ports.InMemoryCancelBus(ttl_s=10, clock=clock)
        observed = []
        callback = lambda: observed.append(bus.is_cancelled("s", "t"))
        unsubscribe = bus.subscribe("s", "t", callback)
        unsubscribe()
        bus.subscribe("s", "t", callback)
        bus.subscribe("other", "t", callback)
        bus.publish_cancel("s", "t")
        bus.publish_cancel("s", "t")
        self.assertTrue(bus.is_cancelled("s", "t"))
        self.assertFalse(bus.is_cancelled("s", "other"))
        self.assertFalse(bus.is_cancelled("other", "t"))
        self.assertEqual(observed, [True])
        bus.subscribe("s", "t", callback)
        self.assertEqual(observed, [True, True])
        clock.return_value = 10
        self.assertFalse(bus.is_cancelled("s", "t"))

    def test_failing_cancel_subscriber_does_not_block_others(self):
        bus = ports.InMemoryCancelBus()
        notified = Mock()
        bus.subscribe("s", "t", Mock(side_effect=ValueError("取消失败")))
        bus.subscribe("s", "t", notified)
        with self.assertRaises(ExceptionGroup):
            bus.publish_cancel("s", "t")
        notified.assert_called_once_with()

    def test_sliding_window_is_isolated_by_tier_and_client(self):
        clock = Mock(return_value=0)
        limiter = ports.InMemoryRateLimiter({"read": (2, 10), "voice": (1, 30)}, clock=clock)
        self.assertEqual(limiter.check("read", "a"), ports.RateLimitDecision(True, 1, 0, "read"))
        clock.return_value = 3
        self.assertEqual(limiter.check("read", "a").remaining, 0)
        self.assertEqual(limiter.check("read", "a"), ports.RateLimitDecision(False, 0, 7, "read"))
        self.assertTrue(limiter.check("read", "b").allowed)
        for tier in ("voice", "preview", "agent"):
            self.assertTrue(limiter.check(tier, "a").allowed)
        clock.return_value = 10
        self.assertTrue(limiter.check("read", "a").allowed)
        self.assertEqual(limiter.check("read", "a").retry_after_s, 3)
        self.assertFalse(limiter.check("voice", "a").allowed)
        with self.assertRaises(ValueError):
            ports.InMemoryRateLimiter({"agent": (1, 0)})

    def test_token_projection_and_daily_rollover(self):
        today = Mock(return_value=date(2026, 12, 31))
        breaker = ports.InMemoryCostBreaker(daily_token_limit=10, today=today)
        breaker.record(6, 2, 0.03)
        self.assertTrue(breaker.allow(2))
        self.assertFalse(breaker.allow(3))
        self.assertEqual(breaker.snapshot()["tokens"], 8)
        breaker.record(0, 2, 0)
        self.assertFalse(breaker.allow())
        today.return_value = date(2027, 1, 1)
        self.assertTrue(breaker.allow(10))
        self.assertEqual(breaker.snapshot(), {"date": "2027-01-01", "tokens": 0, "cost_rmb": 0})

    def test_cost_breaker_trips_at_exact_decimal_limit(self):
        breaker = ports.InMemoryCostBreaker(daily_cost_rmb_limit=1)
        for _ in range(10):
            self.assertTrue(breaker.allow())
            breaker.record(1, 1, 0.1)
        self.assertFalse(breaker.allow())
        self.assertEqual(breaker.snapshot()["cost_rmb"], 1.0)
        for usage in ((-1, 0, 0), (0, -1, 0), (1, 1, -1), (1, 1, float("nan"))):
            with self.assertRaises(ValueError):
                breaker.record(*usage)
        with self.assertRaises(ValueError):
            breaker.allow(-1)


class AsyncPortTests(unittest.IsolatedAsyncioTestCase):
    async def test_noop_spans_propagate_exceptions(self):
        telemetry = ports.NoOpTelemetrySink()
        labels = {"role": "QueryAgent"}
        with telemetry.span("turn", {"id": 1}):
            telemetry.inc_counter("calls", labels)
            async with telemetry.span("tool", labels):
                telemetry.observe_histogram("latency", 1.5, labels)
                telemetry.set_gauge("size", 1, labels)
        with self.assertRaises(TimeoutError):
            async with telemetry.span("failed"):
                raise TimeoutError
        with self.assertRaises(ValueError):
            with telemetry.span("failed"):
                raise ValueError

    async def test_queue_fifo_ack_and_dead_letter(self):
        queue = ports.InMemoryAsyncQueue()
        first = ports.QueueJob("a", "search", {"ids": ["v"]}, 0)
        second = ports.QueueJob("b", "index", {"source": "x"}, 1)
        await queue.enqueue(first)
        await queue.enqueue(second)
        self.assertEqual(await queue.size(), 2)
        first.payload["ids"].clear()
        job = await queue.dequeue()
        self.assertEqual((job.jobId, job.payload["ids"]), ("a", ["v"]))
        self.assertEqual(await queue.size(), 1)
        with self.assertRaises(ValueError):
            await queue.enqueue(first)
        await queue.ack("a")
        failed = await queue.dequeue()
        self.assertEqual(failed, second)
        failed.payload.clear()
        await queue.dead_letter("b", "超时")
        self.assertEqual(queue.dead_letters, [(second, "超时")])
        self.assertIsNone(await queue.dequeue())
        self.assertEqual(await queue.size(), 0)
        with self.assertRaises(KeyError):
            await queue.ack("b")


class SchemaTests(unittest.TestCase):
    def test_field_names_by_category_and_version(self):
        v3_fields = {
            "switchType", "caseMaterial", "mountStructure", "connectivity", "hasKnob", "hasScreen",
        }
        self.assertEqual(set(V3_KEYBOARD_FIELDS), v3_fields)
        self.assertEqual(all_field_names(), tuple(SCHEMA_REGISTRY["keyboard"]))
        for category in ("keyboard", "keycap", "switch"):
            with self.subTest(category=category):
                self.assertEqual(all_field_names(category), tuple(SCHEMA_REGISTRY[category]))
                expected = tuple(name for name in SCHEMA_REGISTRY[category] if name not in v3_fields)
                self.assertEqual(all_field_names(category, v3=False), expected)
        self.assertNotIn("material", all_field_names())
        self.assertIn("material", all_field_names("keycap"))
        self.assertIn("requiredQty", all_field_names("switch"))

    def test_tool_schema_matches_catalog_and_keeps_metadata_separate(self):
        for v3 in (True, False):
            with self.subTest(v3=v3):
                schema = export_criteria_tool_schema(v3=v3)
                self.assertEqual(json.loads(json.dumps(schema)), schema)
                self.assertEqual(schema["required"], ["changes"])
                self.assertFalse(schema["additionalProperties"])
                args = schema["properties"]
                self.assertEqual(set(args), {"changes", "semanticQuery", "negativeExclusions"})
                self.assertEqual(args["semanticQuery"]["type"], "string")
                self.assertEqual(args["negativeExclusions"]["type"], "array")
                self.assertEqual(args["negativeExclusions"]["items"], NegativeExclusion.model_json_schema())
                self.assertFalse(args["changes"]["additionalProperties"])
                changes = args["changes"]["properties"]
                expected = {f.name for f in fields(SearchCriteria)}
                if not v3:
                    expected -= V3_KEYBOARD_FIELDS.keys()
                self.assertEqual(set(changes), expected)
                self.assertFalse(any("default" in prop for prop in changes.values()))
                for key in ("minFen", "maxFen"):
                    self.assertEqual({p["type"] for p in changes[key]["anyOf"]}, {"integer", "null"})
                    self.assertIn("整数分", changes[key]["description"])

    def test_registry_choices_and_nullable_types(self):
        changes = export_criteria_tool_schema()["properties"]["changes"]["properties"]
        for name, spec in V3_KEYBOARD_FIELDS.items():
            with self.subTest(name=name):
                types = {p["type"]: p for p in changes[name]["anyOf"]}
                self.assertIn("null", types)
                if spec.choices:
                    self.assertEqual(types["string"]["enum"], list(spec.choices))
                else:
                    self.assertIn("boolean", types)
        self.assertEqual(changes["colors"]["items"]["enum"], list(SCHEMA_REGISTRY["keyboard"]["colors"].choices))

    def test_exports_do_not_mutate_registry_or_legacy_wire_format(self):
        schema = export_criteria_tool_schema()
        schema["properties"]["changes"]["properties"]["colors"]["items"]["enum"].clear()
        self.assertTrue(SCHEMA_REGISTRY["keyboard"]["colors"].choices)
        self.assertNotEqual(export_criteria_tool_schema(), schema)
        self.assertEqual(from_wire("maxYuan", 499.99), ("maxFen", 49999))
        with self.assertRaises(ValueError):
            from_wire("maxFen", 49999)


if __name__ == "__main__":
    unittest.main()
