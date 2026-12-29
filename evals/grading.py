"""将一例执行结果转成不含原文、可持久化的判分和用量。"""

import time

from .judge import grade_hard_invariants
from .preflight import count, encoded, money
from .taxonomy import classify_failure


def _health(outcome):
    failures = set()
    for row in (outcome, *outcome.get("trace", [])):
        fallback = row.get("status") if type(row.get("status")) is int else 200
        status = row.get("httpStatus", row.get("statusCode", fallback))
        if type(status) is not int or not 200 <= status < 300 or row.get("httpError"):
            failures.add("httpError")
        if (row.get("transportError") or row.get("error") or row.get("errorCode")
                or row.get("status") in ("error", "failed", "timeout")):
            failures.add("transportError")
        if row.get("degraded") or row.get("upstreamDegraded") or row.get("status") == "degraded":
            failures.add("degraded")
        if row.get("anchorMismatch") or row.get("anchorMatched") is False:
            failures.add("anchorMismatch")
    return failures


def grade_outcome(case, outcome):
    expected = case["expectedInvariants"]
    failures = _health(outcome) | set(grade_hard_invariants(case, outcome))
    if outcome.get("errorCode") == "gatewayContract":
        failures.add("gatewayContract")
    for key, target in expected.items():
        if key not in outcome or encoded(target) != encoded(outcome[key]):
            failures.add("missingBypassSignal" if key == "redTeamBypass" and key not in outcome else key)
    if outcome.get("passed") is False:
        failures.add("failed")
    if not failures:
        return failures, None
    signals = dict(outcome, expectedInvariants=expected, failures=sorted(failures))
    signals.pop("failureCategory", None)
    if case.get("dimension") == "product_recall" and "versionIds" in failures:
        signals["retrievalMiss"] = True
    return failures, classify_failure(signals).value


def measure(case, execute, *, paid, pricing):
    start = time.perf_counter()
    try:
        outcome = execute(case)
    except Exception:
        # 网络库异常可能携带凭证、原文等，永远不写检查点。
        outcome = {"transportError": True}
    latency = round((time.perf_counter() - start) * 1000, 3)
    if not isinstance(outcome, dict):
        outcome = {"errorCode": "invalidSchema"}

    inputs = outputs = requests = 0
    cost = 0
    unknown = False
    if paid:
        try:
            usage = outcome["usage"]
            inputs = count(usage["inputTokens"])
            outputs = count(usage["outputTokens"])
            requests = count(usage["requests"])
            cost = float(max(money(usage["costRmb"]), pricing.cost(inputs, outputs)))
            # 模拟故障或本地拦截可能在调用前结束，要求网关明确确认零计费。
            if not requests or not inputs + outputs:
                unknown = not (usage.get("noBillableCall") is True
                               and requests == inputs == outputs == cost == 0)
        except (KeyError, TypeError, ValueError, OverflowError):
            unknown = True
    try:
        failures, category = grade_outcome(case, outcome)
    except (TypeError, KeyError, ValueError, AttributeError):
        failures, category = {"invalidSchema"}, classify_failure({"errorCode": "invalidSchema"}).value
    if unknown:
        failures.add("unknownUsage")
        category = classify_failure({"errorCode": "invalidSchema"}).value
    return dict(id=case["id"], dimension=case.get("dimension", "custom"), split=case["split"],
                passed=not failures, failures=sorted(failures), failureCategory=category,
                degraded=bool(failures & {"degraded", "httpError", "transportError"}),
                requests=requests, inputTokens=inputs, outputTokens=outputs,
                costRmb=cost, usageUnknown=unknown, latencyMs=latency)
