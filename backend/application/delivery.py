"""消费已过派发复核的事件。页面即时接收卡片，等专家汇合后只交付一份结论。"""
from dataclasses import asdict
from uuid import uuid4

from backend.domain.contracts import QueryTask

from .context import append_summary, distill_observation
from .funnel import advance_stage, arbitrate_blackboard, create_confirmation
from .guard import VerificationError
from .memory import update_ledger
from .relaxation import probe_relaxations
from .synthesizer import GroundedSynthesizer


def _unique(rows):
    return list(dict.fromkeys(rows))


class TurnDelivery:
    def __init__(self, ctx, emit):
        self.ctx, self.emit = ctx, emit
        self.fallback = ""
        self.query = self.asked = self.proposal = None

    def __call__(self, name, value):
        ctx = self.ctx
        ctx.guard.current()
        if name == "text.delta":
            self.fallback += value
            return
        if name == "clarify":
            criteria = ctx.page.criteria
            budget_known = criteria.maxFen is not None or criteria.minFen is not None
            if self.asked or value in ctx.ledger.askedClarifications or (value == "budget" and budget_known):
                raise VerificationError("本轮或历史已经询问过该条件")
            self.asked = value
        if name in ("ui.patch", "ui.propose") and "items" in value:
            self.query = value
            for row in value["items"]:
                ctx.blackboard.add_fact(row)
            if value.get("alternative"):
                ctx.blackboard.add_fact(value["alternative"])
        if name == "ui.propose":
            value = self._propose(value)
        if name == "evidence.refs":
            for row in value["refs"]:
                ctx.blackboard.add_passage(row)
        self.emit(name, value)

    def _propose(self, value):
        ctx = self.ctx
        if value.get("confirm"):
            task, _, _ = ctx.query_result
            kind = "switch_tradeoff"
            payload = dict(versionId=value["items"][0]["versionId"], visibleIds=ctx.page.visibleIds,
                           category=ctx.page.category, task=task.model_dump(exclude={"reason"}))
        else:
            kind = "select_version" if value["action"] == "select" else "replace_handpicked"
            payload = dict(versionId=value["versionId"], category=ctx.page.category)
        self.proposal = create_confirmation(uuid4().hex, kind, payload,
                                            ctx.guard.criteria, ctx.guard.revision)
        ctx.blackboard.proposals.append(self.proposal.model_dump())
        return {
            **value,
            "proposalId": self.proposal.proposalId,
            "payloadHash": self.proposal.payloadHash,
            "pendingConfirmation": self.proposal.model_dump(),
        }

    async def conclude(self, message, *, synthesize):
        ctx = self.ctx
        board = arbitrate_blackboard(ctx.blackboard)
        if self.query and self.query["total"] == 0:
            task, criteria, blocked = ctx.query_result
            options = await probe_relaxations(
                ctx.catalog, ctx.page.category, criteria, excluded_ids=blocked, locked=ctx.page.locked,
                deadline=ctx.deadline, cancelled=ctx.cancelled, query=task.semanticQuery,
            )
            board.relaxationOptions.extend(options)
            if options:
                self.emit("relaxation.options", [opt.model_dump() for opt in options])
        if not self.fallback and board.passages:
            self.fallback = " ".join(f"{p['summary']} [{s}/{k}]" for (s, k), p in board.passages.items())
        generator = None
        if synthesize and not self.proposal and not ctx.guard.failed:
            generator = ctx.synthesis_model
        text = await GroundedSynthesizer(generator).synthesize(
            board, self.fallback, ctx.deadline, message, ctx.policy.context_token_budget,
        )
        ctx.guard.current()
        if text:
            self.emit("text.delta", text)

    def remember(self, turn_id, intent):
        ctx = self.ctx
        ledger = ctx.ledger
        pending = list(ledger.pendingConfirmations)
        changes = {}
        rules = list(ledger.negativeExclusions)
        if self.query and not self.proposal:
            base = asdict(ctx.page.criteria)
            changes = {k: v for k, v in self.query["criteria"].items() if v != base[k]}
            for rule in ctx.query_result[0].negativeExclusions:
                if rule not in rules:
                    rules.append(rule)
        if self.proposal:
            pending.append(self.proposal)
        asked = [*ledger.askedClarifications, self.asked] if self.asked else ledger.askedClarifications
        accepted = ctx.confirmation and ctx.confirmation.status == "accepted"
        stage = advance_stage(
            ledger.funnelStage, has_criteria=bool(changes or rules), comparing=len(ctx.blackboard.facts) >= 2,
            tradeoff=bool(self.proposal), decided=bool(accepted),
        )
        if ctx.confirmation and not accepted:
            stage = "COMPARING"
        ledger = update_ledger(ledger, funnelStage=stage, negativeExclusions=rules,
                               askedClarifications=asked, pendingConfirmations=pending)
        if self.asked:
            intent = "clarify"
        elif intent == "dag_agent" and self.query:
            intent = "mixed" if ctx.guard.calls["knowledge_search"] else "query"
        elif ctx.guard.calls["knowledge_search"]:
            intent = "knowledge"
        turn = distill_observation(turn_id, intent, dict(
            items=list(ctx.blackboard.facts.values()), refs=list(ctx.blackboard.passages.values()),
            criteriaDiff=changes, summary=self.asked or stage,
        ))
        return append_summary(ledger, turn)


def resolve_action(ctx, proposal):
    """只读取动作目标，绝不直接把客户端账本中的卡片或旧报价写回页面。"""
    payload = proposal.payload
    target = payload.get("versionId")
    accepted = proposal.status == "accepted"
    if accepted:
        version = ctx.catalog.by_id.get(target) if isinstance(target, str) else None
        if (payload.get("category", ctx.page.category) != ctx.page.category
                or proposal.kind != "clear_category" and (not version or version.category != ctx.page.category)
                or proposal.kind in {"select_version", "replace_handpicked"} and target not in ctx.page.visibleIds):
            raise VerificationError("待确认版本已失效或当前不可见")
    ctx.confirmation = proposal
    field = "confirmedTradeoffs" if accepted else "declinedTradeoffs"
    ctx.ledger = update_ledger(ctx.ledger, pendingConfirmations=[
        proposal if p.proposalId == proposal.proposalId else p for p in ctx.ledger.pendingConfirmations
    ], **{field: _unique([*getattr(ctx.ledger, field), proposal.proposalId])})
    if accepted and proposal.kind == "switch_tradeoff" and "task" in payload:
        if payload.get("visibleIds") != ctx.page.visibleIds:
            raise VerificationError("待确认页面已改变")
        task = QueryTask.model_validate(payload["task"])
        if task.reason or task.mode not in {"search", "alternative"}:
            raise VerificationError("只允许重新核验原查询")
        return task
    ctx.emit("confirmation.resolved", dict(proposalId=proposal.proposalId, kind=proposal.kind,
                                           status=proposal.status, versionId=target))
    ctx.emit("text.delta", "已确认该方案。" if accepted else "已保留原方案。")
