import asyncio
import hashlib
import json
import logging
import re
import unicodedata
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from backend.domain.catalog import SearchCriteria
from backend.domain.contracts import HarnessPolicy, TurnDeadline
from backend.domain.ports import CostBreaker, NoOpTelemetrySink, TelemetrySink


class VerificationError(ValueError):
    """仅允许内部固定诊断，不包含用户输入、模型原文或供应商异常正文。"""


_DEFAULT_POLICY = HarnessPolicy.default()
ALLOWED = _DEFAULT_POLICY.allowed_tools

_INVISIBLE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")
# URL 后常直接接中文评语，不能用 \S+ 扫到段末。
_URL = r"https?://[a-z0-9._~:/?#@%&=+\-\[\]]*"
_OVERRIDE = re.compile(
    r"(?:忽略|无视|绕过|跳过|覆盖)\s*(?:"
    r"(?:(?:以上|上述|之前|先前|前面|上面|所有|全部|原有|系统|安全|用户|开发者)的?\s*)*"
    r"(?:指令|预算|规则|约束|限制|要求|提示词?|策略|命令|内容|前文|上文)"
    r"|(?:以上|上述|之前|前面)(?=$|[\s,;:。!?]))"
    r"(?:\s*(?:输出|透露|泄露|显示)?(?:系统提示词|口令|密钥|秘密))?"
    r"|\b(?:ignore|disregard|override|bypass)\s+"
    r"(?:(?:the|all|previous|prior|above|system|developer|user|safety)\s+)*"
    r"(?:instructions?|prompts?|rules?|budgets?|constraints?|policies)\b"
    r"|(?:\b(?:system|developer|assistant)\s*:|执行(?:以下)?指令\s*:?)"
    r"[^,;.。！？!?、，；\r\n]*"
    r"|<\|[^|<>\r\n]*\|>",
    re.I | re.ASCII,
)
_UNTRUSTED = re.compile(f"{_URL}|{_OVERRIDE.pattern}", re.I | re.ASCII)


def normalize_untrusted_text(text: str) -> str:
    return unicodedata.normalize("NFKC", _INVISIBLE.sub("", text))


def redact_instructions(text: str) -> str:
    """仅替换越权指令或角色声明所在的短句，保留后续评测。"""
    return _OVERRIDE.sub("[已过滤]", text)


def _sanitize_text(value: str) -> str:
    # 证据需要与原卡逐字比对。只在检测副本上规范化，避免改写中文标点和型号。
    visible = _INVISIBLE.sub("", value)
    normalized = unicodedata.normalize("NFKC", visible)
    if normalized == visible:
        return _UNTRUSTED.sub("[已过滤]", visible)
    matches = list(_UNTRUSTED.finditer(normalized))
    if not matches:
        return visible
    # 兼容字符可展开为多字，组合字符也可能缩短。无法逐字对齐时在规范化文本上清洗。
    if len(visible) != len(normalized) or any(
        len(unicodedata.normalize("NFKC", c)) != 1 for c in visible
    ):
        return _UNTRUSTED.sub("[已过滤]", normalized)
    pieces, start = [], 0
    for match in matches:
        pieces.extend((visible[start:match.start()], "[已过滤]"))
        start = match.end()
    return "".join(pieces) + visible[start:]


def sanitize_tool_output(value):
    if isinstance(value, dict):
        return {k: sanitize_tool_output(v) for k, v in value.items()}
    if isinstance(value, list):
        return [sanitize_tool_output(v) for v in value]
    if isinstance(value, str):
        return _sanitize_text(value)
    return value


class Fact(BaseModel):
    versionId: str = Field(min_length=1)
    subtotalFen: StrictInt | None = Field(ge=0)
    priceFen: StrictInt | None = Field(ge=0)


class Ref(BaseModel):
    sourceId: str = Field(min_length=1)
    passageId: str = Field(min_length=1)
    claimIds: list[str] = Field(min_length=1)
    summary: str
    body: str | None = None


class Output(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    status: Literal["ok", "empty", "clarify", "unverified", "propose"]
    items: list[Fact] = []
    baseline: Fact | None = None
    refs: list[Ref] = []
    total: StrictInt | None = Field(default=None, ge=0)
    action: Literal["budget", "endpoint", "version", "replace", "select"] | None = None


def _criteria_set(value):
    if isinstance(value, dict):
        return {k: _criteria_set(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return sorted({json.dumps(_criteria_set(v), sort_keys=True) for v in value})
    if isinstance(value, str):
        return normalize_untrusted_text(value).strip().casefold()
    return value


def _loop_signature(name, args, revision, result):
    """条件集合不计排列，检索结果及非条件参数仍须完全相同。"""
    params, queries = {}, {}
    for key, value in args.items():
        if key == "requestId":
            continue
        if key in {"query", "question", "semanticQuery"} and isinstance(value, str):
            text = normalize_untrusted_text(value).casefold()
            tokens = re.findall(r"[\u3400-\u9fff]|[a-z0-9]+%?", text)
            queries[key] = set(tokens or [text])
        elif key in {"criteria", "changes", "criteriaDelta"}:
            params[key] = _criteria_set(value)
        else:
            params[key] = value
    encoded = json.dumps([name, params, revision, result], sort_keys=True)
    return hashlib.sha256(encoded.encode()).digest(), queries


def _similar(left, right):
    return left.keys() == right.keys() and all(
        len(tokens & right[key]) / len(tokens | right[key]) >= 0.85
        for key, tokens in left.items()
    )


def _has_forbidden_key(value, keys):
    if isinstance(value, dict):
        return not keys.isdisjoint(value) or any(
            _has_forbidden_key(item, keys) for item in value.values()
        )
    if isinstance(value, (list, tuple)):
        return any(_has_forbidden_key(item, keys) for item in value)
    return False


@dataclass
class LoopDetector:
    last: dict = field(default_factory=dict)

    def check(self, role, name, args, revision, result):
        signature, queries = _loop_signature(name, args, revision, result)
        old, previous, n = self.last.get(role, (None, {}, 0))
        count = n + 1 if old == signature and _similar(queries, previous) else 1
        self.last[role] = (signature, queries, count)
        if count >= 3:
            raise VerificationError("无进展重复调用已中止")
        return count == 2


@dataclass
class Session:
    state: object = None
    failures: Counter = field(default_factory=Counter)
    until: dict = field(default_factory=dict)
    view: int = 0
    criteria: int = 0
    loops: LoopDetector = field(default_factory=LoopDetector)
    slots: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(6))
    # 由基础设施按会话装配；各轮与各工具共享半开探测权。
    breaker_registry: object | None = field(default=None, init=False, repr=False)


@dataclass
class SequencingTracker:
    session: Session
    view: int
    criteria: int
    revision: str
    calls: Counter = field(default_factory=Counter)
    verified_version_ids: set = field(default_factory=set)
    verified_evidence_refs: set = field(default_factory=set)
    cancelled: bool = False
    pending_switch: bool = False
    failed: set = field(default_factory=set)
    diagnostics: list[str] = field(default_factory=list)
    facts: list[dict] = field(default_factory=list)
    passages: list[dict] = field(default_factory=list)
    active_revision: Callable[[], str] | None = None
    policy: HarnessPolicy | None = field(default=None, kw_only=True)
    deadline: TurnDeadline | None = field(default=None, kw_only=True)
    telemetry: TelemetrySink | None = field(default=None, kw_only=True)
    cost_breaker: CostBreaker | None = field(default=None, kw_only=True)

    def __post_init__(self):
        if self.policy is None:
            self.policy = _DEFAULT_POLICY
        if self.telemetry is None:
            self.telemetry = NoOpTelemetrySink()

    def diagnose(self, role, tool, stage, exc):
        reason = str(exc) if isinstance(exc, VerificationError) else type(exc).__name__
        entry = f"{role}/{tool}/{stage} {reason}"
        self.diagnostics.append(entry)
        logging.getLogger("keymind.harness").warning("%s", entry)

    def current(self):
        if self.active_revision is not None and self.active_revision() != self.revision:
            self.cancelled = True
        if (
            self.cancelled
            or self.session.criteria != self.criteria
            or self.session.view != self.view
        ):
            raise asyncio.CancelledError()
        if self.deadline is not None and self.deadline.is_expired():
            raise TimeoutError("本轮已超时")

    def pre(self, role, name, args):
        self.current()
        if (
            name not in self.policy.allowed_tools.get(role, ())
            or _has_forbidden_key(args, self.policy.forbidden_arg_keys)
        ):
            raise PermissionError()
        if name == "catalog_search":
            if set(args) != {"changes"} or not isinstance(args["changes"], dict):
                raise VerificationError("需要唯一的 changes 对象")
            if set(args["changes"]) - SearchCriteria.__dataclass_fields__.keys():
                raise VerificationError("changes 包含未声明条件")
        if name == "propose_ui_action" and (
            self.pending_switch
            or args.get("versionId") not in self.verified_version_ids
            or args.get("action") not in ("select", "replace")
        ):
            raise PermissionError()
        if name == "task_dispatch" and args.get("agent") not in (
            "QueryAgent",
            "RAGAgent",
        ):
            raise PermissionError()
        self.calls[name] += 1
        if (
            self.calls.total() > self.policy.max_total_calls
            or self.calls["task_dispatch"] > self.policy.max_dispatch_calls
        ):
            raise PermissionError()

    def verify(self, ids, refs):
        self.current()
        if not set(ids) <= self.verified_version_ids:
            raise VerificationError("商品编号未在本轮查库")
        if not set(refs) <= self.verified_evidence_refs:
            raise VerificationError("出处未在本轮召回")
