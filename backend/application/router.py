"""只对整句可解释的指令走确定性路径。混合需求、推测和歧义交给主智能体。"""

import json
import re
from dataclasses import asdict, dataclass
from typing import Literal

from pydantic import TypeAdapter

from backend.domain.catalog import SearchCriteria
from backend.domain.contracts import (
    MemoryLedger, NegativeExclusion, PendingConfirmation, PreviewHandover, QueryTask,
)
from backend.infrastructure.semantic_schema import COLORS, SCHEMA_REGISTRY, all_field_names

from .funnel import expire_stale_confirmations, resolve_confirmation


@dataclass(frozen=True)
class Route:
    kind: Literal["help", "confirmation", "query", "dag_agent"]
    text: str = ""
    task: QueryTask | None = None
    confirmation: PendingConfirmation | None = None


_DAG = Route("dag_agent")
_HELP = re.compile(r"(?:你好呀?|您好|嗨|hi|hello|help|帮助|怎么用|你能做什么|你能干什么|使用说明)[？?]?", re.I)
_DECISION = re.compile(
    r"(?:(确认|同意|接受|好的?|可以|是的|没问题|yes|ok)|(拒绝|取消|不同意|不接受|不要|不换|不用了|保持原样|no))"
    r"(换轴)?(?:\s*(?:proposalId\s*[:=]\s*)?([a-z0-9][a-z0-9_.:-]*))?", re.I
)
_AMOUNT = r"[0-9]{1,7}(?:\.[0-9]{1,2})?(?![\d.%％键颗]|配列)"
_BUDGET = re.compile(
    rf"(预算)?(上限|下限|不超过|至少|最多|最高|最低)?(改为|改到|改成|为|是)?([￥¥]?)({_AMOUNT})"
    rf"(元|块)?(?:[到至~～—–-]({_AMOUNT})[元块]?)?(以内|以下|以上|起)?"
)
_CRITERIA = TypeAdapter(SearchCriteria)
_DEFAULTS = asdict(SearchCriteria())


def is_open_recommendation(message: str) -> bool:
    return bool(re.fullmatch(
        r"(?:请)?(?:帮我|给我|想|我想)?(?:推荐|选|挑|买)(?:一下|几款|一款|两款|一个|一把|个|把)?"
        r"(?:机械)?(?:键盘|键帽|轴体)?(?:吧|好吗)?[。!！?？]*",
        re.sub(r"\s+", "", message),
    ))


def _get(obj, name, default=None):
    return obj.get(name, default) if isinstance(obj, dict) else getattr(obj, name, default)


def _resolve(match, ledger, criteria_revision, catalog_revision, proposal_id, payload_hash):
    yes, _, switch, explicit = match.groups()
    if explicit and proposal_id is not None and explicit != proposal_id:
        return _DAG
    target = explicit or proposal_id
    current = expire_stale_confirmations(ledger, criteria_revision, catalog_revision)
    items = [p for p in current.pendingConfirmations
             if p.status == "pending" and (target is None or p.proposalId == target)]
    if len(items) != 1 or (payload_hash is not None and payload_hash != items[0].payloadHash):
        return _DAG
    if switch and items[0].kind != "switch_tradeoff":
        return _DAG
    result = resolve_confirmation(items[0], bool(yes), criteria_revision, catalog_revision, payload_hash)
    return Route("confirmation", confirmation=result)


def _fen(amount):
    yuan, _, fraction = amount.partition(".")
    return int(yuan) * 100 + int(fraction.ljust(2, "0"))


def _budget(match, base):
    budget, bound, verb, symbol, amount, unit, end, suffix = match.groups()
    if not any((budget, bound, verb, symbol, unit, end, suffix)):
        return {}
    if end:
        if bound or suffix:
            raise ValueError
        return {"minFen": _fen(amount), "maxFen": _fen(end)}
    lower = bound in ("至少", "最低", "下限") or suffix in ("以上", "起")
    upper = bound in ("不超过", "最多", "最高", "上限") or suffix in ("以内", "以下")
    if lower and upper:
        raise ValueError
    if not lower and not upper and base.get("minFen") is not None:
        if base.get("maxFen") is not None:
            raise ValueError
        lower = True
    return {"minFen" if lower else "maxFen": _fen(amount)}


def _option(text, category, exclusions):
    if text in {"预算不限", "取消预算"}:
        return {"minFen": None, "maxFen": None}
    text = re.sub(r"^(?:只看|必须要?|一定要|想要|只要|要|带|改成|换成|改为)", "", text)
    negative = text.startswith(("不要", "排除"))
    word = text[2:] if negative else text
    if category == "keyboard" and word in ("数字区", "独立数字区"):
        return {"numpad": not negative}
    if word in COLORS.values():
        if not negative:
            return {"colors": [word]}
        exclusions.append(NegativeExclusion(field="color", value=word))
        return {}
    if word.endswith("%配列"):
        word = word[:-2]
    for key, spec in SCHEMA_REGISTRY[category].items():
        aliases = spec.aliases
        if key == "material" and word.upper() in spec.choices:
            aliases = {word: word.upper()}
        for alias, value in aliases.items():
            if key == "colors" or alias.casefold() != word.casefold():
                continue
            if not negative:
                return {key: value}
            if isinstance(value, bool):
                return {key: False}
            if key == "wireless" and value == "must":
                return {key: "wired_only"}
            if key in ("layout", "switchType", "caseMaterial", "mountStructure") and value:
                exclusions.append(NegativeExclusion(field=key, value=value))
                return {}
            raise ValueError
    raise ValueError


def _parse(text, base, category, exclusions):
    if re.search(r"\d\s+\d", text):
        raise ValueError
    changes = {}
    for clause in re.split("[,，、;；]", re.sub(r"\s+", "", text)):
        clause = clause.removeprefix("请")
        update = {}
        if amount := _BUDGET.match(clause):
            update = _budget(amount, base)
            if update:
                clause = clause[amount.end():]
        if clause:
            update.update(_option(clause, category, exclusions))
        if changes.keys() & update.keys():
            raise ValueError
        changes.update(update)
    return changes


def pre_route(message, page, ledger: MemoryLedger, preview_handover=None, *,
              criteria_revision=None, catalog_revision=None, proposal_id=None, payload_hash=None) -> Route:
    text = message.strip().rstrip("！!。.")
    if _HELP.fullmatch(text):
        return Route("help", text="可以说出预算和偏好，也可以点选两款比较。")
    if criteria_revision is None:
        criteria_revision = _get(page, "criteriaRevision")
    if catalog_revision is None:
        catalog_revision = _get(page, "catalogRevision", ledger.catalogRevision)
    pending = any(p.status == "pending" for p in ledger.pendingConfirmations)
    preview_ack = preview_handover is not None and text == "确认" and not pending and proposal_id is None
    if not preview_ack and (decision := _DECISION.fullmatch(text)):
        return _resolve(decision, ledger, criteria_revision, catalog_revision, proposal_id, payload_hash)
    base = _get(page, "criteria", {})
    if isinstance(base, SearchCriteria):
        base = asdict(base)
    category, locked = _get(page, "category", "keyboard"), _get(page, "locked", ())
    exclusions = []
    try:
        if preview_handover is not None:
            handover = PreviewHandover.model_validate(preview_handover)
            stale = criteria_revision is not None and handover.criteriaRevision != criteria_revision
            if not handover.confirmed or stale:
                return _DAG
            changes = handover.criteria
        else:
            changes = _parse(text, base, category, exclusions)
            if not changes and not exclusions:
                return _DAG
        # 完整预览可含其他品类的默认字段。只传当前品类，保留显式 null 和空数组撤销语义。
        allowed = set(all_field_names(category))
        if any(k not in _DEFAULTS or changes[k] != _DEFAULTS[k] for k in changes.keys() - allowed):
            return _DAG
        delta = {k: v for k, v in changes.items() if k in allowed and k not in locked}
        _CRITERIA.validate_json(json.dumps({**base, **delta}), strict=True)
        return Route("query", task=QueryTask(criteriaDelta=delta, negativeExclusions=exclusions))
    except (ValueError, KeyError, TypeError):
        return _DAG
