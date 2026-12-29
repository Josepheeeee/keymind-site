"""客户端账本是筛选与引用线索，永不作为当前商品或知识证据。"""
from dataclasses import dataclass, field

from pydantic import TypeAdapter

from backend.domain.catalog import SearchCriteria
from backend.domain.contracts import MemoryLedger, NegativeExclusion, compute_payload_hash

from .context import compact_json, distill_observation
from .guard import Session

_CRITERIA = TypeAdapter(SearchCriteria)


@dataclass
class AgentSession(Session):
    ledger: MemoryLedger = field(default_factory=MemoryLedger)
    turns: int = 0


def update_ledger(ledger, **changes):
    return ledger.model_copy(update=changes).compact()


def _references(obj, versions, passages):
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key in {"versionId", "versionIds", "visibleIds", "ids", "excludeIds", "boundVersionIds",
                       "resolvedVersionIds", "passageId", "passageIds", "citedPassageIds"}:
                target = passages if "passage" in key.lower() else versions
                target.update(x for x in (value if isinstance(value, list) else [value])
                              if isinstance(x, str))
            _references(value, versions, passages)
        if obj.get("field") == "versionId" and isinstance(obj.get("value"), str):
            versions.add(obj["value"])
    elif isinstance(obj, list):
        for row in obj:
            _references(row, versions, passages)


def hydrate_session(raw, catalog, knowledge) -> AgentSession:
    if isinstance(raw, MemoryLedger):
        raw = raw.model_dump()
    ledger = (MemoryLedger.model_validate_json(raw) if isinstance(raw, (str, bytes))
              else MemoryLedger.model_validate(raw))
    if ledger.schemaVersion != 1:
        raise ValueError("无法识别的记忆账本版本")
    versions = set(ledger.rejectedVersionIds + ledger.staleVersionIds)
    versions.update(x.value for x in ledger.negativeExclusions if x.field == "versionId")
    passages = set(ledger.stalePassageIds)
    _references(ledger.model_dump(), versions, passages)
    stale = versions.difference(catalog.by_id)
    valid = {card["passageId"] for card in getattr(knowledge, "cards", ())
             if card["passageId"] in passages and knowledge.valid(card)}
    revoked = passages - valid
    turns = []
    for t in ledger.recentTurns:
        # 丢弃客户端自然语言和非条件字段，避免把历史报价、原文或指令带回模型。
        _CRITERIA.validate_json(compact_json(t.criteriaDiff), strict=True)
        turns.append(distill_observation(t.turnId, t.intent, dict(
            items=[{"versionId": v} for v in t.resolvedVersionIds if v not in stale],
            refs=[{"passageId": p} for p in t.citedPassageIds if p in valid],
            criteriaDiff=t.criteriaDiff,
        )))
    pending = []
    for proposal in ledger.pendingConfirmations:
        ids, refs = set(), set()
        _references(proposal.payload, ids, refs)
        if proposal.status == "pending" and (
            ids & stale or refs & revoked or proposal.catalogRevision != catalog.revision
            or proposal.payloadHash != compute_payload_hash(proposal.payload)
        ):
            proposal = proposal.model_copy(update={"status": "expired", "payload": {}})
        pending.append(proposal)
    ledger = update_ledger(ledger, catalogRevision=catalog.revision, recentTurns=turns,
                           pendingConfirmations=pending, staleVersionIds=sorted(stale),
                           stalePassageIds=sorted(revoked))
    return AgentSession(ledger=ledger, turns=len(turns))


_CORE = {"switchType": "switch_type", "mountStructure": "mount_structure",
         "caseMaterial": "case_material", "color": "color_family", "layout": "layout_pct"}


def _attribute(version, name):
    row = getattr(version, "_card", version)
    if not isinstance(row, dict):
        return getattr(row, "colorFamily" if name == "color" else name, None)
    key = "colorFamily" if name == "color" and "colorFamily" in row else name
    value = row.get(key)
    spec = row.get("coreSpecs", {}).get(_CORE.get(name))
    if spec is not None:
        value = None if spec.get("unknown") else spec.get("value")
    return value


def _normalized(field, value):
    token = str(value).strip().casefold()
    if field == "layout":
        token = token.removesuffix("%").removesuffix(".0")
        return {"tkl": "87", "104": "100", "108": "100"}.get(token, token)
    return token


def is_excluded(version, exclusions: list[NegativeExclusion]) -> bool:
    for rule in exclusions:
        actual = _attribute(version, rule.field)
        # 明确排除也是硬条件。未知属性不能声称已满足。
        value = _normalized(rule.field, actual)
        unwanted = _normalized(rule.field, rule.value)
        if actual is None or value in {"", "未知", "unknown"} or value == unwanted:
            return True
        if rule.field == "color" and unwanted.removesuffix("色") in value:
            return True
    return False


def apply_exclusions(candidates, exclusions):
    return [v for v in candidates if not is_excluded(v, exclusions)]


def excluded_ids(catalog, ledger, extra=()):
    rules = [*ledger.negativeExclusions, *extra]
    ids = set(ledger.rejectedVersionIds)
    if rules:
        ids.update(k for k, v in catalog.by_id.items() if is_excluded(v, rules))
    return ids
