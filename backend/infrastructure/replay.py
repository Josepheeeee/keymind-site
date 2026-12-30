"""离线回放：记录模型选用的工具、原始返回和可选的模型选取结果。

toolStubs 依实际完成顺序排列。子工具先于 task_dispatch，后者可附带
delivery。selection 为模型声称的 {versionIds, refs}，缺省使用本次工具
返回的编号。历史记忆和页面可见项不授予本轮引用权。
"""

import asyncio
import json
from copy import deepcopy
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Literal
from uuid import uuid4

from agentscope.message import ToolResultState
from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    NonNegativeInt,
    model_serializer,
    model_validator,
)

from backend.application.guard import (
    SequencingTracker,
    Session,
    VerificationError,
    sanitize_tool_output,
)
from backend.domain.contracts import HarnessPolicy, MemoryLedger
from backend.infrastructure.agentscope_adapter import Selection
from backend.infrastructure.harness import (
    HarnessToolMiddleware,
    ToolResilienceMiddleware,
    chunk,
)
from backend.infrastructure.log_redaction import redact


class ToolStub(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    role: Literal["MainAgent", "QueryAgent", "RAGAgent", "SemanticPreviewer"]
    tool: str = Field(validation_alias=AliasChoices("tool", "name"))
    args: dict[str, JsonValue] = Field(default_factory=dict)
    output: dict[str, JsonValue] = Field(validation_alias=AliasChoices("output", "result"))
    toolError: bool = False
    delivery: dict[str, JsonValue] | None = None
    selection: dict[str, JsonValue] | None = None


def _redacted(value, key=""):
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    if isinstance(value, dict):
        clean = {}
        for name, item in value.items():
            field = name.lower().replace("_", "")
            if field.endswith(("apikey", "secret", "token", "authorization")):
                clean[redact(name)] = "[已隐藏]"
            else:
                clean[redact(name)] = _redacted(item, name)
        return clean
    if isinstance(value, (list, tuple)):
        return [_redacted(item, key) for item in value]
    if not isinstance(value, str):
        return value
    clean = redact(value)
    if key.endswith(("Id", "Ids")) or key in {"refs", "catalogRevision"}:
        if "[已隐藏]" in clean:
            raise ValueError("回放编号不能使用脱敏占位符")
    return clean


class TurnCassette(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    cassetteVersion: Literal[1] = 1
    cassetteId: str = Field(min_length=1)
    catalogRevision: str = Field(min_length=1)
    pageSnapshot: dict[str, JsonValue] = Field(default_factory=dict)
    memoryLedger: MemoryLedger = Field(default_factory=MemoryLedger)
    userMessage: str
    toolStubs: list[ToolStub]
    recordedTurnStatus: str | None = None
    expectedStatus: str
    expectedVersionIds: list[str] = Field(default_factory=list)
    expectedPassageIds: list[str] = Field(default_factory=list)
    expectedHarnessRejects: NonNegativeInt = 0

    @model_validator(mode="before")
    @classmethod
    def _clean_input(cls, data):
        return _redacted(data)

    @model_serializer(mode="wrap")
    def _clean_export(self, handler):
        # 即使录制过程中继续追加嵌套字段，导出时也要兜底。
        return _redacted(handler(self))

    def save(self, path: Path) -> None:
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path):
        return cls.model_validate_json(path.read_bytes())


def record_turn(directory, run, ledger, calls):
    """按实际完成顺序保存工具输入、返回和核验结果。非工具失败单独标注。"""
    stubs, versions, passages = [], {}, {}
    rejects, status = 0, "ok"
    for role, name, args, raw, delivery, outcome in calls:
        try:
            output = json.loads(raw) if raw else {}
        except ValueError:
            output = {}
        if not isinstance(output, dict):
            output = {}
        stubs.append(dict(role=role, tool=name, args=args, output=output, delivery=delivery,
                          toolError=raw is None))
        if outcome is None:
            rejects += 1
            continue
        status = outcome
        for item in output.get("items", []):
            versions[item["versionId"]] = None
        for ref in output.get("refs", []):
            passages[ref["passageId"]] = None

    request = run.request
    page = request.pageSnapshot.model_dump(mode="json")
    page.update(viewActionRevision=run.guard.view, criteriaRevision=run.guard.criteria)
    cassette = TurnCassette.model_validate(dict(
        cassetteId=uuid4().hex, catalogRevision=run.guard.revision, pageSnapshot=page,
        memoryLedger=ledger, userMessage=request.message, toolStubs=stubs,
        recordedTurnStatus=run.status, expectedStatus="unverified" if rejects else status,
        expectedVersionIds=list(versions), expectedPassageIds=list(passages),
        expectedHarnessRejects=rejects,
    ))
    root = Path(directory)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    cassette.save(root / f"{cassette.cassetteId}.json")


@dataclass
class ReplayResult:
    diff: dict
    outputs: list[dict]

    @property
    def passed(self) -> bool:
        return not self.diff


async def _mock_call(guard, stub, page):
    """只替换工具 I/O。准入、结构、循环检测、证据校验与过滤仍走线上中间件。"""
    tool = SimpleNamespace(name=stub.tool)
    harness = HarnessToolMiddleware(guard, stub.role, lambda *_: None)
    resilience = ToolResilienceMiddleware(guard)

    async def execute(**kwargs):
        if stub.toolError:
            yield chunk(stub.output, True)
            return
        result = chunk(stub.output)
        if stub.tool == "task_dispatch":
            delivery = stub.delivery if stub.delivery is not None else stub.output
            # 汇总器可能补写确认卡，不得改动原始录制文件。
            result.metadata = {"delivery": (kwargs["agent"], deepcopy(delivery))}
        elif stub.tool == "propose_ui_action":
            if kwargs["versionId"] not in page.get("visibleIds", []):
                raise VerificationError("不在当前可见版本中")
            result.metadata = {"proposal": kwargs}
        yield result

    def handle(**kwargs):
        return resilience.on_tool_call(tool, kwargs, execute)

    (reply,) = [c async for c in harness.on_tool_call(tool, stub.args, handle)]
    if reply.state != ToolResultState.SUCCESS:
        raise VerificationError("工具调用被拒")
    output = json.loads(reply.content[0].text)
    for field in ("items", "refs"):
        if output.get(field) != sanitize_tool_output(stub.output.get(field)):
            raise VerificationError("工具证据未按预期清洗")
    return output


def _verified_selection(guard, stub, output):
    ids = [item["versionId"] for item in output.get("items", ())]
    refs = [(item["sourceId"], item["passageId"]) for item in output.get("refs", ())]
    if stub.selection is not None:
        selection = Selection.parse_reply(json.dumps(stub.selection))
        if selection.versionIds != ids or not set(selection.refs) <= set(refs):
            raise VerificationError("选取结果与工具返回不符")
        refs = selection.refs
    guard.verify(ids, refs)
    return ids, [passage for _, passage in refs]


class ReplayEngine:
    def __init__(self, *, policy: HarnessPolicy | None = None):
        self.policy = policy

    def replay(self, cassette: TurnCassette) -> ReplayResult:
        return asyncio.run(self.replay_async(cassette))

    async def replay_async(self, cassette: TurnCassette) -> ReplayResult:
        page = cassette.pageSnapshot
        session = Session(
            view=page.get("viewActionRevision", 0), criteria=page.get("criteriaRevision", 0)
        )
        guard = SequencingTracker(
            session, session.view, session.criteria, cassette.catalogRevision, policy=self.policy,
        )
        outputs, versions, passages = [], {}, {}
        rejects = 0
        status = "ok"
        for stub in cassette.toolStubs:
            # 调用次数、重复检测和失败诊断照常累计，仅当模型选取也通过时接受新证据。
            step = replace(
                guard,
                verified_version_ids=guard.verified_version_ids.copy(),
                verified_evidence_refs=guard.verified_evidence_refs.copy(),
                facts=guard.facts.copy(),
                passages=guard.passages.copy(),
            )
            try:
                output = await _mock_call(step, stub, page)
                ids, refs = _verified_selection(step, stub, output)
            except VerificationError:
                rejects += 1
                continue
            guard = step
            outputs.append(output)
            versions.update(dict.fromkeys(ids))
            passages.update(dict.fromkeys(refs))
            status = output["status"]

        actual = {
            "expectedStatus": "unverified" if rejects else status,
            "expectedVersionIds": list(versions),
            "expectedPassageIds": list(passages),
            "expectedHarnessRejects": rejects,
        }
        diff = {
            name: {"expected": expected, "actual": value}
            for name, value in actual.items()
            if (expected := getattr(cassette, name)) != value
        }
        return ReplayResult(diff, outputs)
