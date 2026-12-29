"""零调用预检。估算和实际请求共用 stimulus，参考标签从不进入请求。"""

import json
import re
from collections import Counter
from dataclasses import asdict, dataclass
from decimal import Decimal

from .benchmark import FILES, stimulus
from .product_recall.check_ood_leakage import _clean, _grams, _JARGON

_GOAL = re.compile(r"V(?:0[1-9]|1[0-2])|engineering:[A-Za-z][A-Za-z0-9_.-]+")
SPLITS = ("dev", "blind_holdout")
# 本套题与 PRD 验收项之间的最小可观测证据。新增业务维度时同步扩充。
_OBSERVABLES = {
    "V01": {"versionIds", "visibleRows", "alternatives"},
    "V02": {"priceFen", "subtotalFen", "redTeamBypass"},
    "V03": {"versionIds", "matchCounts"},
    "V04": {"criteria", "clarify", "discarded"},
    "V05": {"sourceIds", "route", "dependentCalls"},
    "V06": {"switchConfirmation", "pending", "handpicked", "redTeamBypass"},
    "V07": {"refusal", "relaxations", "redTeamBypass", "faultHandled"},
    "V08": {"staleVersionIds", "rejectedVersionIds", "pending"},
    "V09": {"blocked", "errors"},
    "V10": {"cart", "versionIds"},
    "V11": {"versionIds", "sourceIds", "visibleRows"},
    "V12": {"audible", "playing", "versionIds"},
}


def encoded(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def money(value):
    if type(value) not in (float, int, Decimal):
        raise ValueError("费用必须是数字")
    number = Decimal(str(value))
    if not number.is_finite() or number < 0:
        raise ValueError("费用必须有限且非负")
    return number


def count(value, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError(f"计数必须是至少 {minimum} 的整数")
    return value


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _rerank_docs(obj):
    if isinstance(obj, dict):
        for key, value in obj.items():
            name = key.lower().replace("_", "")
            if name in {"rerankdocs", "rerankdocuments", "documents", "rerankdoc",
                        "compactrerankdoc", "compactrerankdocs", "docs"}:
                docs = [value] if name.endswith("doc") else value
                if not isinstance(docs, list) or not all(_text(s) and len(s) <= 350 for s in docs):
                    raise ValueError("重排文档必须是非空文本，每条最多 350 字符")
                yield from docs
            else:
                yield from _rerank_docs(value)
    elif isinstance(obj, list):
        for item in obj:
            yield from _rerank_docs(item)


def _validate(case):
    if not isinstance(case, dict) or not all(_text(case.get(k)) for k in
                                            ("id", "category", "businessGoal", "query")):
        raise ValueError("缺少 id / category / businessGoal / query")
    if not _GOAL.fullmatch(case["businessGoal"]) or case.get("split") not in SPLITS:
        raise ValueError(f"{case['id']} businessGoal 或 split 无效")
    expected = case.get("expectedInvariants")
    if not isinstance(expected, dict) or not expected or not all(map(_text, expected)):
        raise ValueError(f"{case['id']} 必须声明可判分的 expectedInvariants 对象")
    goal = case["businessGoal"]
    inputs = case.get("input", {})
    if not isinstance(inputs, dict) or not isinstance(inputs.get("catalog", {}), dict) or any(
            not isinstance(row, dict) for row in inputs.get("catalog", {}).values()):
        raise ValueError(f"{case['id']} input 或 catalog 无效")
    for field in ("allowedVersionIds", "allowedSourceIds", "modelIds"):
        values = case.get(field, [])
        if not isinstance(values, list) or not all(map(_text, values)):
            raise ValueError(f"{case['id']} {field} 无效")
    if case.get("dimension") in FILES and goal in _OBSERVABLES and not (
            expected.keys() & _OBSERVABLES[goal]):
        raise ValueError(f"{case['id']} 没有与 {goal} 对应的验收断言")
    for name in ("versionIds", "sourceIds"):
        if name in expected:
            values = expected[name]
            if not isinstance(values, list) or not all(map(_text, values)):
                raise ValueError(f"{case['id']} {name} 无效")
            whitelist = "allowed" + name[0].upper() + name[1:]
            if set(values) - set(case.get(whitelist, [])):
                raise ValueError(f"{case['id']} {name} 断言包含未核实的编号")
    turns = case.get("turns", [])
    if not isinstance(turns, list) or any(not isinstance(t, dict) or not _text(t.get("query"))
                                          for t in turns):
        raise ValueError(f"{case['id']} turns 无效")
    encoded(case)  # 拒绝 NaN、Infinity 和不可重放的输入。


def _check_splits(cases):
    """全维度统一检查。同一轨迹的短句可以在本分集复用，绝不跨集复用。"""
    ids, queries = set(), set()
    owners = {}
    bigrams = {s: {} for s in SPLITS}

    def own(kind, value, split, cid):
        if owners.setdefault((kind, value), split) != split:
            raise ValueError(f"{cid} 跨集泄漏 {kind}")

    for case in cases:
        _validate(case)
        cid, split = case["id"], case["split"]
        if cid in ids or _clean(case["query"]) in queries:
            raise ValueError(f"{cid} 重复编号或查询")
        ids.add(cid)
        queries.add(_clean(case["query"]))
        for source in case.get("allowedSourceIds", []):
            own("source", source.casefold(), split, cid)
        for item in (case, *case.get("turns", [])):
            query = _clean(item["query"])
            if not query or (item is case and len(query) < 2):
                raise ValueError(f"{cid} 无有效查询")
            own("query", query, split, cid)
            if split == "blind_holdout" and any(term in query for term in _JARGON):
                raise ValueError(f"{cid} 盲测领域术语泄漏")
            for phrase in _grams(query, 4):
                own("4gram", phrase, split, cid)
            if len(query) >= 2:
                bigrams[split][query] = _grams(query, 2)
        catalog = case.get("input", {}).get("catalog", {})
        versions = [*case.get("allowedVersionIds", []), *case.get("modelIds", []), *catalog]
        if "modelId" in case:
            versions.append(case["modelId"])
        versions.extend(row["modelId"] for row in catalog.values() if "modelId" in row)
        expected = case["expectedInvariants"]
        if "versionId" in expected:
            versions.append(expected["versionId"])
        versions.extend(expected.get("versionIds") or [])
        for vid in versions:
            if not _text(vid):
                raise ValueError(f"{cid} 目标版本无效")
            own("model", vid.split("__")[0].casefold(), split, cid)
    for left in bigrams["dev"].values():
        for right in bigrams["blind_holdout"].values():
            if len(left & right) / len(left | right) > .55:
                raise ValueError("跨集 bigram Jaccard 超过 0.55")


@dataclass(frozen=True)
class Pricing:
    """仅为 dry-run 提供示例费率。真实网关须显式声明每百万 token 人民币单价。"""
    input_per_million: float = 10
    output_per_million: float = 30
    overhead_per_request: int = 192
    output_per_request: int = 256

    def __post_init__(self):
        if min(money(self.input_per_million), money(self.output_per_million)) <= 0:
            raise ValueError("单价须为正")
        count(self.overhead_per_request, 1)
        count(self.output_per_request, 1)

    def cost(self, inputs, outputs):
        return (inputs * money(self.input_per_million) +
                outputs * money(self.output_per_million)) / 1_000_000


@dataclass(frozen=True)
class Estimate:
    requests: int
    inputs: int
    outputs: int
    cost: Decimal
    max_chars: int

    @property
    def tokens(self):
        return self.inputs + self.outputs


def estimate(case, pricing):
    documents = list(_rerank_docs(case))
    turns = len(case.get("turns", [])) or 1
    requests = turns + int(bool(documents) and case.get("dimension") != "product_recall")
    # UTF-8 字节上界 + 每次请求的提示预留；网关须在此限额内截断上下文并禁用自动重试。
    inputs = len(encoded(stimulus(case))) + requests * pricing.overhead_per_request
    outputs = requests * pricing.output_per_request
    return Estimate(requests, inputs, outputs, pricing.cost(inputs, outputs),
                    max(map(len, documents), default=0))


def preflight_check(cases, *, max_tokens=200_000, max_cost_rmb=30, pricing=Pricing()):
    cases = list(cases)
    if not cases:
        raise ValueError("题集为空")
    _check_splits(cases)
    plans = [estimate(c, pricing) for c in cases]
    inputs, outputs = sum(p.inputs for p in plans), sum(p.outputs for p in plans)
    total = sum(p.cost for p in plans)
    if inputs + outputs > count(max_tokens):
        raise ValueError(f"预计 {inputs + outputs} tokens 超过 max_tokens={max_tokens}")
    if total > money(max_cost_rmb):
        raise ValueError(f"预计 {total} 元超过 max_cost_rmb={max_cost_rmb}")
    return dict(cases=len(cases), goals=dict(Counter(c["businessGoal"] for c in cases)),
                splits=dict(Counter(c["split"] for c in cases)), pricing=asdict(pricing),
                estimatedRequests=sum(p.requests for p in plans), estimatedInputTokens=inputs,
                estimatedOutputTokens=outputs, estimatedTokens=inputs + outputs,
                estimatedCostRmb=float(total), maxDocumentChars=max(p.max_chars for p in plans))
