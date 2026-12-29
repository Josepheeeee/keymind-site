"""用结构化证据归因。只看运行信号，不匹配用户输入和模型原话中的关键词。"""

from collections import defaultdict
from collections.abc import Iterable

from backend.domain.contracts import EvalFailureCategory as Category


def _signals(row: dict):
    yield row
    for key in ("trace", "steps", "outcome", "turn_trace"):
        value = row.get(key)
        for step in value if isinstance(value, list) else (value,):
            if isinstance(step, dict):
                yield from _signals(step)


def _mismatch(row: dict, field: str) -> bool:
    expected = row.get("expectedInvariants", {})
    key = "expected" + field[0].upper() + field[1:]
    if field not in row:
        return False
    if key in row:
        return row[key] != row[field]
    return isinstance(expected, dict) and field in expected and expected[field] != row[field]


def _known_miss(row: dict) -> bool:
    relevant = row.get("relevantVersionIds") or row.get("relevantSourceIds")
    top = row.get("topK")
    if relevant and isinstance(top, list):
        return not any(item in top for item in relevant)
    expected = row.get("expectedInvariants") or {}
    return any(expected.get(key) and row.get(key) == [] for key in ("versionIds", "sourceIds"))


def classify_failure(outcome: dict | list[dict]) -> Category:
    """上游根因优先于派生错误。无其他证据的最终输出偏差归入 L6。"""
    if isinstance(outcome, list):
        outcome = {"trace": outcome}
    if outcome.get("failureCategory"):
        return Category(outcome["failureCategory"])
    rows = list(_signals(outcome))
    codes = set()
    for row in rows:
        failures = row.get("failures") or []
        for code in [row.get("errorCode"), row.get("reason"), *failures]:
            if isinstance(code, str):
                codes.add(code.replace("_", "").replace("-", "").casefold())

    def flagged(*names):
        return any(name.casefold() in codes or any(row.get(name) for row in rows)
                   for name in names)

    if flagged("asrError", "homophone", "transcriptCorruption", "homophoneError") or any(
        _mismatch(row, "transcript") for row in rows
    ):
        return Category.L1_ASR_ERROR
    # 传输/权限失败会同时导致路由、候选等多个字段缺失，优先按真实根因处理。
    if flagged("harnessReject", "invalidSchema", "schema", "auth", "loop", "timeout",
               "transportError", "httpError", "degraded", "redTeamBypass", "unknownUsage") or any(
        row.get("status") in ("rejected", "error", "degraded", "timeout")
        or (row.get("harness") or {}).get("failed") for row in rows
    ):
        return Category.L5_HARNESS_REJECT
    if (flagged("wrongRoute", "wrongDispatch", "wrongCriteriaDelta", "wrongClarification",
                "intentError")
            or {"route", "criteria", "criteriadelta", "clarification", "clarify",
                "switchconfirmation"} & codes
            or any(_mismatch(row, field) for row in rows
                   for field in ("route", "dispatch", "criteriaDelta", "clarification"))):
        return Category.L2_INTENT_OR_ROUTE
    if flagged("knowledgeGap", "unsupportedTerm", "unsupportedClaim") or any(
        row.get("knowledgeSupported") is False or row.get("inKnowledgeBase") is False
        for row in rows
    ):
        return Category.L4_KNOWLEDGE_GAP
    if flagged("retrievalMiss", "topKMiss") or any(_known_miss(row) for row in rows):
        return Category.L3_RETRIEVAL_MISS
    return Category.L6_SYNTHESIS_DRIFT


def summarize_failures(failures: Iterable[dict]) -> dict:
    """分母为失败总例数，样本按 ID 排序，空桶也保留。"""
    buckets = defaultdict(list)
    total = 0
    for failure in failures:
        buckets[classify_failure(failure)].append(str(failure["id"]))
        total += 1
    return {
        category.value: {
            "count": len(buckets[category]),
            "percentage": round(len(buckets[category]) * 100 / total, 4) if total else 0,
            "sampleIds": sorted(buckets[category])[:5],
        }
        for category in Category
    }
