"""选购阶段、单次澄清、证据冲突和确认状态。所有判定只依赖显式输入。"""

import math
import re
from collections import Counter
from typing import get_args

from backend.domain.contracts import (
    BlackboardConflict, FunnelStage, MemoryLedger, PendingConfirmation,
    TurnBlackboard, compute_payload_hash,
)


def advance_stage(stage: FunnelStage, *, has_criteria=False, comparing=False,
                  tradeoff=False, decided=False) -> FunnelStage:
    """同一选购目标只前进。纯知识或寒暄不重置进度。"""
    stages = get_args(FunnelStage)
    signals = (True, has_criteria, comparing, tradeoff, decided)
    reached = max(i for i, signal in enumerate(signals) if signal)
    return stages[max(stages.index(stage), reached)]


_DIMENSIONS = {
    "budget": "预算", "layout": "配列", "wireless": "连接",
    "switchType": "轴体类型", "quiet": "静音轴",
}


def _read(row, key):
    return row.get(key) if isinstance(row, dict) else getattr(row, key, None)


def _value(row, dim):
    if dim == "budget":
        amount = _read(row, "subtotalFen")
        if amount is None:
            amount = _read(row, "priceFen")
        return amount if type(amount) is int and amount >= 0 else None
    value = _read(row, dim)
    if dim == "switchType" and value is None:
        spec = (_read(row, "coreSpecs") or {}).get("switch_type") or {}
        if not spec.get("unknown"):
            value = spec.get("value")
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().casefold() not in {"", "未知", "unknown"}:
        return value
    return None


def _gain(rows, dim):
    counts = Counter(_value(row, dim) for row in rows)
    counts.pop(None, None)
    if len(counts) < 2:
        return 0
    n = sum(counts.values())
    sizes = counts.values()
    if dim == "budget":
        # 一次只能问一个预算界限。按最平衡的有效切分算增益，不能把每个报价当一个类别。
        left = best = 0
        for price in sorted(counts):
            left += counts[price]
            best = max(best, min(left, n - left))
        sizes = (best, n - best)
    # 未知值不参与切分，覆盖率低的属性相应降权。
    return sum(k * math.log2(n / k) for k in sizes) / len(rows)


def choose_best_clarification(candidates, active_criteria, asked) -> str | None:
    if len(candidates) <= 50:
        return None
    best, score = None, 0
    known = {"budget": ("minFen", "maxFen"), "wireless": ("wireless", "connectivity")}
    for dim, label in _DIMENSIONS.items():
        keys = known.get(dim, (dim,))
        if dim in asked or label in asked:
            continue
        if any(k in asked or _read(active_criteria, k) is not None for k in keys):
            continue
        gain = _gain(candidates, dim)
        if gain > score:
            best, score = dim, gain
    return best


_QUIET = re.compile(r"(?<!不)(?:安静|静音|小声|声音小|低噪|quiet\b)|不吵", re.I)


def _claims_quiet(value):
    if isinstance(value, dict):
        return any(_claims_quiet(v) for v in value.values())
    if isinstance(value, list):
        return any(_claims_quiet(v) for v in value)
    return isinstance(value, str) and _QUIET.search(value)


def arbitrate_blackboard(blackboard: TurnBlackboard) -> TurnBlackboard:
    """同一版本的同类冲突只记录一次，后续汇总不得把听感当声级。"""
    seen = {(item.kind, item.subject) for item in blackboard.conflicts}
    for version_id, fact in blackboard.facts.items():
        level = fact.get("dba")
        if type(level) in (float, int) and math.isfinite(level):
            continue
        if ("subjective_sound", version_id) in seen or not _claims_quiet(fact.get("narratives")):
            continue
        blackboard.add_conflict(BlackboardConflict(
            kind="subjective_sound", subject=version_id,
            detail="评测描述声音较轻，当前版本缺少实测声级。",
            resolution="社区听感不能代替实测分贝，无法据此比较声级。",
        ))
    return blackboard


def create_confirmation(proposal_id, kind, payload, criteria_revision, catalog_revision):
    if not proposal_id.strip():
        raise ValueError("缺少确认编号")
    return PendingConfirmation(
        proposalId=proposal_id, kind=kind, payload=payload,
        expiresAtRevision=criteria_revision, catalogRevision=catalog_revision,
        payloadHash=compute_payload_hash(payload),
    )


def _current(item, criteria_revision, catalog_revision):
    return (
        item.expiresAtRevision == criteria_revision
        and item.catalogRevision == catalog_revision
        and item.payloadHash == compute_payload_hash(item.payload)
    )


def resolve_confirmation(confirmation: PendingConfirmation, accepted: bool,
                         criteria_revision, catalog_revision, payload_hash=None) -> PendingConfirmation:
    """只允许待确认项发生一次状态变化，过期提案不能被重新激活。"""
    if confirmation.status != "pending" or type(accepted) is not bool:
        raise ValueError("无效或重复的确认")
    if not _current(confirmation, criteria_revision, catalog_revision):
        status = "expired"
    elif payload_hash is not None and payload_hash != confirmation.payloadHash:
        raise ValueError("确认内容不匹配")
    else:
        status = "accepted" if accepted else "rejected"
    return confirmation.model_copy(update={"status": status})


def expire_stale_confirmations(ledger: MemoryLedger, criteria_revision, catalog_revision) -> MemoryLedger:
    items = [
        item.model_copy(update={"status": "expired"})
        if item.status == "pending" and not _current(item, criteria_revision, catalog_revision)
        else item
        for item in ledger.pendingConfirmations
    ]
    if items == ledger.pendingConfirmations:
        return ledger
    return MemoryLedger.model_validate({**ledger.model_dump(), "pendingConfirmations": items})
