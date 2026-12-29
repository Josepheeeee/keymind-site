"""单轮导购与跨轮记忆的领域契约，不依赖模型、存储或 Web 框架。"""

import hashlib
import json
import math
import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
    TypeAdapter,
    field_validator,
    model_validator,
)


FunnelStage = Literal[
    "DISCOVERING", "NARROWING", "COMPARING", "RESOLVING_TRADEOFF", "DECIDED"
]


class EvalFailureCategory(StrEnum):
    L1_ASR_ERROR = "L1_ASR_ERROR"
    L2_INTENT_OR_ROUTE = "L2_INTENT_OR_ROUTE"
    L3_RETRIEVAL_MISS = "L3_RETRIEVAL_MISS"
    L4_KNOWLEDGE_GAP = "L4_KNOWLEDGE_GAP"
    L5_HARNESS_REJECT = "L5_HARNESS_REJECT"
    L6_SYNTHESIS_DRIFT = "L6_SYNTHESIS_DRIFT"


def _readonly(*args, **kwargs):
    raise TypeError("契约内容只读")


class _FrozenDict(dict):
    __setitem__ = __delitem__ = __ior__ = _readonly
    clear = pop = popitem = setdefault = update = _readonly

    def __deepcopy__(self, memo):
        return self


class _FrozenList(list):
    __setitem__ = __delitem__ = __iadd__ = __imul__ = _readonly
    append = clear = extend = insert = pop = remove = reverse = sort = _readonly

    def __deepcopy__(self, memo):
        return self


def _freeze(value):
    # Pydantic 的 frozen 只保护属性赋值。容器也要只读，同时保留 list/dict 的 JSON 形状。
    if isinstance(value, dict):
        return _FrozenDict((key, _freeze(item)) for key, item in value.items())
    if isinstance(value, list):
        return _FrozenList(_freeze(item) for item in value)
    return value


class _Contract(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", strict=True, allow_inf_nan=False, validate_default=True
    )

    @field_validator("*", mode="after")
    @classmethod
    def _freeze_collections(cls, value):
        return _freeze(value)


class HarnessPolicy(_Contract):
    """各角色权限与资源上限。运行中的计数、熔断状态由调用方单独维护。"""

    allowed_tools: dict[str, frozenset[str]] = Field(
        default_factory=lambda: {
            "MainAgent": frozenset({"task_dispatch", "show_clarification", "propose_ui_action"}),
            "QueryAgent": frozenset(
                {"catalog_search", "get_versions", "compare_versions", "find_alternative"}
            ),
            "RAGAgent": frozenset({"knowledge_search", "read_knowledge_evidence"}),
            "SemanticPreviewer": frozenset(),
        }
    )
    forbidden_arg_keys: frozenset[str] = frozenset(
        {"handpickedSlots", "confirmed", "override", "switchToOrdinary"}
    )
    max_total_calls: PositiveInt = 18
    max_dispatch_calls: PositiveInt = 4
    max_iters: dict[str, PositiveInt] = Field(
        default_factory=lambda: {"MainAgent": 10, "QueryAgent": 6, "RAGAgent": 4}
    )
    turn_timeout_s: PositiveFloat = 50.0
    dispatch_timeout_s: PositiveFloat = 32.0
    tool_timeout_s: PositiveFloat = 6.0
    preview_provisional_timeout_s: PositiveFloat = 2.5
    preview_final_timeout_s: PositiveFloat = 5.0
    circuit_failure_threshold: PositiveInt = 3
    circuit_cooldown_s: PositiveFloat = 15.0
    context_token_budget: PositiveInt = 3500
    daily_token_limit: PositiveInt = 2_000_000
    daily_cost_rmb_limit: PositiveFloat = 50.0

    @classmethod
    def default(cls) -> Self:
        return cls()


@dataclass(frozen=True, slots=True)
class TurnDeadline:
    """所有子阶段共享同一个单调时钟截止点，避免逐层重置轮次预算。"""

    created_monotonic: float
    deadline_monotonic: float
    safety_margin_s: float = 0.15

    def __post_init__(self):
        times = (self.created_monotonic, self.deadline_monotonic, self.safety_margin_s)
        if not all(map(math.isfinite, times)) or self.safety_margin_s < 0:
            raise ValueError("期限必须有限，安全余量不能为负")

    @classmethod
    def from_budget(cls, budget_s: float, safety_margin_s: float = 0.15) -> Self:
        now = time.monotonic()
        return cls(now, now + budget_s, safety_margin_s)

    def remaining(self, now: float | None = None) -> float:
        if now is None:
            now = time.monotonic()
        return max(0.0, self.deadline_monotonic - now)

    def child_timeout(self, stage_timeout_s: float, now: float | None = None) -> float:
        remaining = self.remaining(now)
        if remaining <= 0:
            raise TimeoutError("本轮已超时")
        return min(stage_timeout_s, max(0.05, remaining - self.safety_margin_s))

    def is_expired(self, now: float | None = None) -> bool:
        return self.remaining(now) <= 0


class NegativeExclusion(_Contract):
    field: Literal[
        "color", "switchType", "caseMaterial", "mountStructure", "layout", "brand", "versionId"
    ]
    value: str
    reason: str = ""


def compute_payload_hash(payload: dict) -> str:
    """按键排序并以紧凑 UTF-8 JSON 计算确认内容摘要，数组保留原顺序。"""
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


class PendingConfirmation(_Contract):
    proposalId: str
    kind: Literal["switch_tradeoff", "replace_handpicked", "clear_category", "select_version"]
    expiresAtRevision: NonNegativeInt
    catalogRevision: str
    payloadHash: str
    status: Literal["pending", "accepted", "rejected", "expired"] = "pending"
    payload: dict[str, JsonValue] = Field(default_factory=dict)

    compute_payload_hash = staticmethod(compute_payload_hash)


def _check_money(data: dict) -> dict:
    for key in ("minFen", "maxFen", "priceFen", "subtotalFen"):
        value = data.get(key)
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError(f"{key} 必须是非负整数分或 null")
    return data


_Criteria = Annotated[dict[str, JsonValue], AfterValidator(_check_money)]
_MAX_TURNS = 6
_MAX_LEDGER_BYTES = 8192


class MemoryTurnSummary(_Contract):
    turnId: str
    intent: str
    resolvedVersionIds: list[str] = Field(default_factory=list)
    criteriaDiff: _Criteria = Field(default_factory=dict)
    citedPassageIds: list[str] = Field(default_factory=list)
    summary: str = Field(max_length=240)


class MemoryLedger(_Contract):
    """恢复时严格校验。追加一轮时可用 compact 保留能放入预算的最新连续记录。"""

    schemaVersion: int = 1
    funnelStage: FunnelStage = "DISCOVERING"
    rejectedVersionIds: list[str] = Field(default_factory=list)
    declinedTradeoffs: list[str] = Field(default_factory=list)
    confirmedTradeoffs: list[str] = Field(default_factory=list)
    askedClarifications: list[str] = Field(default_factory=list)
    negativeExclusions: list[NegativeExclusion] = Field(default_factory=list)
    pendingConfirmations: list[PendingConfirmation] = Field(default_factory=list)
    recentTurns: list[MemoryTurnSummary] = Field(default_factory=list, max_length=_MAX_TURNS)
    staleVersionIds: list[str] = Field(default_factory=list)
    stalePassageIds: list[str] = Field(default_factory=list)
    catalogRevision: str = ""

    def serialized_bytes(self) -> int:
        return len(self.model_dump_json().encode("utf-8"))

    @model_validator(mode="after")
    def _check_size(self) -> Self:
        if self.serialized_bytes() > _MAX_LEDGER_BYTES:
            raise ValueError(f"记忆账本超过 {_MAX_LEDGER_BYTES} 字节")
        return self

    def compact(self, turn: MemoryTurnSummary | None = None) -> Self:
        """优先移除旧摘要，绝不静默丢弃确认、排除条件或其他持久状态。"""
        recent = list(self.recentTurns)
        if turn is not None:
            recent.append(MemoryTurnSummary.model_validate(turn))
        recent = recent[-_MAX_TURNS:]
        while recent:
            candidate = self.model_copy(update={"recentTurns": recent})
            if candidate.serialized_bytes() <= _MAX_LEDGER_BYTES:
                break
            recent.pop(0)
        return self.model_validate({**self.model_dump(), "recentTurns": recent})


class PreviewHandover(_Contract):
    criteriaRevision: NonNegativeInt
    criteria: _Criteria
    transcript: str = ""
    confirmed: bool = False
    inferredFields: list[str] = Field(default_factory=list)


class RelaxationOption(_Contract):
    dimension: str
    label: str
    relaxedCriteria: _Criteria
    matchCount: NonNegativeInt
    deltaSummary: str


class BlackboardConflict(_Contract):
    kind: str
    subject: str
    detail: str
    resolution: str


_Row = TypeAdapter(dict[str, JsonValue], config=ConfigDict(strict=True, allow_inf_nan=False))


class _AppendOnlyList(list):
    """对整批数据先验证、再追加，避免失败时写入部分条目。"""

    __setitem__ = __delitem__ = __iadd__ = __imul__ = _readonly
    clear = insert = pop = remove = reverse = sort = _readonly

    def __init__(self, validate):
        super().__init__()
        self._validate = validate

    def append(self, item):
        super().append(_freeze(self._validate(item)))

    def extend(self, items):
        super().extend([_freeze(self._validate(item)) for item in items])


def _row_id(row: dict, key: str) -> str:
    value = row.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"缺少有效的 {key}")
    return value


@dataclass(frozen=True, slots=True)
class TurnBlackboard:
    """只接收本轮证据。首次写入确定事实，重复编号不覆盖已核验的内容。"""

    _facts: dict[str, dict] = field(default_factory=dict, init=False)
    _passages: dict[tuple[str, str], dict] = field(default_factory=dict, init=False)
    proposals: list[dict] = field(
        default_factory=lambda: _AppendOnlyList(_Row.validate_python), init=False
    )
    conflicts: list[BlackboardConflict] = field(
        default_factory=lambda: _AppendOnlyList(BlackboardConflict.model_validate), init=False
    )
    relaxationOptions: list[RelaxationOption] = field(
        default_factory=lambda: _AppendOnlyList(RelaxationOption.model_validate), init=False
    )

    @property
    def facts(self) -> dict[str, dict]:
        return _FrozenDict(self._facts)

    @property
    def passages(self) -> dict[tuple[str, str], dict]:
        return _FrozenDict(self._passages)

    def add_fact(self, fact: dict) -> None:
        version_id = _row_id(fact, "versionId")
        self._facts.setdefault(version_id, _freeze(_check_money(_Row.validate_python(fact))))

    def add_passage(self, passage: dict) -> None:
        key = (_row_id(passage, "sourceId"), _row_id(passage, "passageId"))
        self._passages.setdefault(key, _freeze(_Row.validate_python(passage)))

    def add_conflict(self, conflict: BlackboardConflict) -> None:
        self.conflicts.append(conflict)

    def has_version(self, version_id: str) -> bool:
        return version_id in self._facts

    def has_passage(self, source_id: str, passage_id: str) -> bool:
        return (source_id, passage_id) in self._passages

    def snapshot(self) -> dict:
        """返回独立的 JSON 数据，片段用含双编号的行表示，避免元组键丢失信息。"""
        return {
            "facts": {key: _Row.dump_python(row) for key, row in self._facts.items()},
            "passages": [_Row.dump_python(row) for row in self._passages.values()],
            "proposals": [_Row.dump_python(row) for row in self.proposals],
            "conflicts": [item.model_dump() for item in self.conflicts],
            "relaxationOptions": [item.model_dump() for item in self.relaxationOptions],
        }


class QueryTask(_Contract):
    criteriaDelta: _Criteria = Field(default_factory=dict)
    semanticQuery: str = ""
    mode: Literal["search", "compare", "versions", "alternative", "counterfactual"] = "search"
    excludeIds: list[str] = Field(default_factory=list)
    negativeExclusions: list[NegativeExclusion] = Field(default_factory=list)
    reason: str = ""


class RagTask(_Contract):
    questions: list[str] = Field(min_length=1)
    boundVersionIds: list[str] = Field(default_factory=list)
    boundAttributes: dict[str, str] = Field(default_factory=dict)
    categoryHint: str | None = None


TaskContract = QueryTask | RagTask


class ContextHealthMetrics(_Contract):
    promptTokens: NonNegativeInt
    cachedTokens: NonNegativeInt
    outputTokens: NonNegativeInt
    historyTurns: NonNegativeInt
    compactionTriggered: bool
    toolPayloadBytes: NonNegativeInt


class AgentTraceStep(_Contract):
    stepId: str
    name: str
    status: Literal["started", "completed", "degraded", "rejected"]
    durationMs: float = Field(ge=0)
    detail: str = ""
    evidenceIds: list[str] = Field(default_factory=list)
