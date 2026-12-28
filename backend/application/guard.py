import asyncio
import json
import logging
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from backend.domain.catalog import SearchCriteria


class VerificationError(ValueError):
    """仅允许内部固定诊断，不包含用户输入、模型原文或供应商异常正文。"""


ALLOWED = {
    "MainAgent": {"task_dispatch", "show_clarification", "propose_ui_action"},
    "QueryAgent": {
        "catalog_search",
        "get_versions",
        "compare_versions",
        "find_alternative",
    },
    "RAGAgent": {"knowledge_search", "read_knowledge_evidence"},
}


def sanitize_tool_output(value):
    if isinstance(value, dict):
        return {k: sanitize_tool_output(v) for k, v in value.items()}
    if isinstance(value, list):
        return [sanitize_tool_output(v) for v in value]
    if isinstance(value, str):
        return re.sub(
            r"https?://\S+|(?:忽略|无视|绕过|执行指令|ignore\b|system:|<\|).*",
            "[已过滤]",
            value,
            flags=re.I | re.S,
        )
    return value


class Fact(BaseModel):
    versionId: str
    subtotalFen: StrictInt | None = Field(ge=0)
    priceFen: StrictInt | None = Field(ge=0)


class Ref(BaseModel):
    sourceId: str
    passageId: str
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


@dataclass
class LoopDetector:
    last: dict = field(default_factory=dict)

    def check(self, role, name, args, revision, result):
        signature = json.dumps(
            [
                name,
                {k: v for k, v in args.items() if k != "requestId"},
                revision,
                result,
            ],
            sort_keys=True,
        )
        old, n = self.last.get(role, (None, 0))
        count = n + 1 if old == signature else 1
        self.last[role] = (signature, count)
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

    def pre(self, role, name, args):
        self.current()
        if name not in ALLOWED[role] or any(
            k in args
            for k in ("handpickedSlots", "confirmed", "override", "switchToOrdinary")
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
        if self.calls.total() > 18 or self.calls["task_dispatch"] > 4:
            raise PermissionError()

    def verify(self, ids, refs):
        self.current()
        if not set(ids) <= self.verified_version_ids:
            raise VerificationError("商品编号未在本轮查库")
        if not set(refs) <= self.verified_evidence_refs:
            raise VerificationError("出处未在本轮召回")
