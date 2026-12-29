"""只持久化结构化轮次。预算使用可复现的离线等价量，不依赖供应商分词器。"""
import hashlib
import json
from dataclasses import asdict, dataclass

from backend.domain.catalog import SearchCriteria
from backend.domain.contracts import (
    ContextHealthMetrics, HarnessPolicy, MemoryLedger, MemoryTurnSummary,
)
from backend.domain.ports import TelemetrySink

WINDOW = 4
DEFAULTS = asdict(SearchCriteria())


def estimate_tokens(text: str) -> int:
    # 一个非 ASCII 字符或三个 ASCII 字符按一个 token 计，尾数向上取整。
    return (sum(1 if ch.isascii() else 3 for ch in text) + 2) // 3


def compact_json(data) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def distill_observation(turn_id, intent, payload) -> MemoryTurnSummary:
    """只摘取引用和变更。按整个序列化对象计费，超长编号整体舍弃，不截成另一个编号。"""
    if estimate_tokens(compact_json(turn_id)) > 30:
        # HTTP 允许 96 个中文字符。只压缩账本键，运行记录仍使用原始 turnId。
        turn_id = "turn-" + hashlib.sha256(turn_id.encode()).hexdigest()[:16]
    diff = {k: v for k, v in payload.get("criteriaDiff", {}).items() if k in DEFAULTS}
    row = dict(turnId=turn_id, intent=intent[:20], criteriaDiff=diff,
               resolvedVersionIds=[r["versionId"] for r in payload.get("items", [])[:3]],
               citedPassageIds=[r["passageId"] for r in payload.get("refs", [])[:3]],
               summary=payload.get("summary", payload.get("status", ""))[:48])
    while True:
        turn = MemoryTurnSummary(**row)
        excess = estimate_tokens(turn.model_dump_json()) - 80
        if excess <= 0:
            return turn
        if row["summary"]:
            row["summary"] = row["summary"][:-excess]
        elif diff:
            diff.popitem()
        elif row["citedPassageIds"]:
            row["citedPassageIds"].pop()
        elif row["resolvedVersionIds"]:
            row["resolvedVersionIds"].pop()
        else:
            raise ValueError("轮次编号超出摘要预算")


def _older(turns):
    changes = {}
    for turn in turns:
        changes.update(turn.criteriaDiff)
    return distill_observation(turns[-1].turnId, "history", {
        "criteriaDiff": changes,
        "items": [{"versionId": v} for t in turns for v in t.resolvedVersionIds][-2:],
        "refs": [{"passageId": p} for t in turns for p in t.citedPassageIds][-2:],
        "summary": "早期筛选与引用",
    })


def append_summary(ledger: MemoryLedger, turn: MemoryTurnSummary) -> MemoryLedger:
    rows = [*ledger.recentTurns, turn]
    if len(rows) > WINDOW:
        rows = [_older(rows[:-WINDOW]), *rows[-WINDOW:]]
    return ledger.model_copy(update={"recentTurns": rows}).compact()


def build_context(page, ledger: MemoryLedger, message="", *, policy=None, history_turns=None):
    """临时注入一次。优先保留最新页面硬条件、全部排除项和待确认凭据。"""
    budget = (policy or HarnessPolicy.default()).context_token_budget
    count = len(ledger.recentTurns) if history_turns is None else history_turns
    active = {k: v for k, v in asdict(page.criteria).items() if v != DEFAULTS[k]}
    body = dict(message=message, category=page.category, criteria=active,
                funnelStage=ledger.funnelStage, catalogRevision=ledger.catalogRevision,
                locked=page.locked, visibleIds=page.visibleIds, handpickedIds=page.handpickedIds,
                negativeExclusions=[[x.field, x.value] for x in ledger.negativeExclusions],
                rejectedVersionIds=ledger.rejectedVersionIds,
                pendingConfirmations=[p.model_dump(exclude={"payload"})
                                      for p in ledger.pendingConfirmations if p.status == "pending"],
                askedClarifications=ledger.askedClarifications,
                declinedTradeoffs=ledger.declinedTradeoffs,
                confirmedTradeoffs=ledger.confirmedTradeoffs)
    if page.focus:
        body["focus"] = page.focus
    rows = ledger.recentTurns
    body["recentTurns"] = [r.model_dump() for r in rows[-WINDOW:]]
    compacted = len(rows) > WINDOW or count > WINDOW
    if len(rows) > WINDOW:
        body["older"] = _older(rows[:-WINDOW]).model_dump()
    while estimate_tokens(text := compact_json(body)) > budget:
        compacted = True
        if "older" in body:
            body.pop("older")
        elif body["recentTurns"]:
            body["recentTurns"].pop(0)
        else:
            # 不能截断用户指令或硬条件后继续请求模型。
            raise ValueError("动态上下文必要状态超过预算")
    return text, ContextHealthMetrics(
        promptTokens=estimate_tokens(text), cachedTokens=0, outputTokens=0,
        historyTurns=count, compactionTriggered=compacted, toolPayloadBytes=0,
    )


@dataclass
class Usage:
    cached: int = 0
    output: int = 0
    payload_bytes: int = 0

    def metrics(self, initial):
        return initial.model_copy(update=dict(cachedTokens=self.cached, outputTokens=self.output,
                                              toolPayloadBytes=self.payload_bytes))


def record_health(metrics: ContextHealthMetrics, sink: TelemetrySink | None = None):
    if sink is not None:
        for name, value in metrics.model_dump().items():
            sink.observe_histogram("context." + name, float(value))
