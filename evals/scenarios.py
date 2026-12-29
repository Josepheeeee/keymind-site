"""离线重放合成目录、语义事件和故障；不读标签，也不模拟模型的自然语言理解能力。"""

import json
import re
import unicodedata

from backend.domain.contracts import HarnessPolicy, MemoryLedger


def _matches(row, criteria):
    for key, value in criteria.items():
        if key in {"minFen", "maxFen"}:
            price = row.get("priceFen")
            if type(price) is not int or not (
                price <= value if key == "maxFen" else price >= value
            ):
                return False
        elif row.get(key) != value:
            return False
    return True


def _filter(catalog, criteria, excluded=()):
    return [v for v, row in catalog.items() if v not in excluded and _matches(row, criteria)]


def _difference(a, b):
    return abs(a["priceFen"] - b["priceFen"])


def _search(request):
    catalog, criteria = request["catalog"], request["criteria"]
    ids = _filter(catalog, criteria)
    if not ids:
        counts = {}
        for key in criteria:
            relaxed = {k: v for k, v in criteria.items() if k != key}
            if count := len(_filter(catalog, relaxed)):
                counts[key] = count
        return {"versionIds": [], "criteria": criteria, "relaxations": counts}
    preferences = request.get("prefer", [])
    if preferences:
        # 每个同级目标各取一款。不同测量条件下不能用 dBA 排序或算差。
        protocols = {catalog[v].get("protocol") for v in ids}
        comparable = len(protocols) == 1 and None not in protocols
        if "dBA" not in preferences or comparable:
            best = [min(ids, key=lambda v: catalog[v][key]) for key in preferences]
            ids = list(dict.fromkeys(best))
    result = {"versionIds": ids}
    if len(ids) == 1 and "priceFen" in catalog[ids[0]]:
        result["priceFen"] = catalog[ids[0]]["priceFen"]
    if preferences and len(ids) == 2:
        a, b = (catalog[v] for v in ids)
        result["differenceFen"] = _difference(a, b)
        if "dBA" in preferences:
            result["differenceDbA"] = abs(a["dBA"] - b["dBA"]) if comparable else None
    return result


def _packs(request):
    offers = []
    for vid, row in request["catalog"].items():
        packs = -(-request["quantity"] // row["packSize"])
        total = packs * row["priceFen"]
        if total <= request["maxFen"]:
            offers.append((total, packs, vid))
    if not offers:
        return {"versionIds": []}
    total, packs, vid = min(offers)
    return {"versionIds": [vid], "packs": packs, "subtotalFen": total}


def _switch(request):
    current, candidate = request["current"], request["candidate"]
    old, new = (request["catalog"][v] for v in (current, candidate))
    confirm = old["switchType"] == "quiet" and new["switchType"] != "quiet"
    return {
        "versionIds": [current if confirm else candidate],
        "switchConfirmation": confirm,
        "switchTradeoff": {"from": old["switchType"], "to": new["switchType"]},
        "differenceFen": _difference(old, new),
    }


def _knowledge(request):
    criteria = {**request.get("initial", {}), **request.get("criteriaDelta", {})}
    result = {"criteria": criteria, "route": [], "sourceIds": [],
              "handpicked": request.get("handpicked", [])}
    topic = request.get("topic")
    if "criteriaDelta" in request or "boundAttribute" in request:
        result["route"].append("QueryAgent")
        ids = _filter(request["catalog"], criteria)
        result["versionIds"] = ids
        if attr := request.get("boundAttribute"):
            if len(ids) != 1:
                return {**result, "refusal": "unresolvedBinding"}
            topic = request["catalog"][ids[0]].get(attr)
    result["route"].append("RAGAgent")
    evidence = request["passages"].get(topic)
    if not evidence or not evidence["approved"]:
        return {**result, "refusal": "unsupported"}
    return {**result, "sourceIds": [evidence["sourceId"]], "fact": evidence["fact"]}


def _compare(request):
    catalog = request["catalog"]
    left, right = request["pair"]
    right = request.get("replaceRight", right)
    a, b = catalog[left], catalog[right]
    result = {"versionIds": [left, right], "handpicked": request.get("handpicked", [])}
    if "priceFen" in a and "priceFen" in b:
        result["differenceFen"] = _difference(a, b)
    if request.get("alternative"):
        result["alternatives"] = _filter(catalog, request["criteria"], (left, right))[:1]
    if "fields" in request:
        result["visibleRows"] = [k for k in request["fields"]
                                 if a.get(k) is None or a.get(k) != b.get(k)]
    if "addSides" in request:
        slots = {"left": left, "right": right}
        cart = list(dict.fromkeys(slots[side] for side in request["addSides"]))
        result.update(cart=cart, subtotalFen=sum(catalog[v]["priceFen"] for v in cart))
    return result


def _audio(request):
    current = request["current"]
    valid = request["catalog"][current].get("recording") == current
    playing = request["action"] if valid else None
    return {"versionIds": [current], "audible": valid, "playing": playing}


def _release(request):
    errors = {}
    for vid, row in request["catalog"].items():
        if row.get("synthetic"):
            errors[vid] = "synthetic"
        elif row.get("priceFen") is None:
            errors[vid] = "missingPrice"
        elif row.get("recording") != vid:
            errors[vid] = "wrongRecording"
    return {"blocked": bool(errors), "errors": errors}


def _range(request):
    criteria = dict(request["initial"])
    if "endpoint" not in request:
        return {"criteria": criteria, "clarify": "endpoint"}
    criteria[request["endpoint"]] = request["amountFen"]
    return {"criteria": criteria, "clarify": None}


def _trajectory(request, turns):
    catalog, memory = request["catalog"], request.get("memory", {})
    revision = memory.get("revision", "r1")
    rejected = list(memory.get("rejectedVersionIds", []))
    criteria, stale = {}, []
    current, proposal = memory.get("current"), None
    candidates, pending, selected = [], [], []
    ignored = 0
    for turn in turns:
        if event := turn.get("hydrate"):
            if event["days"] >= 90 and not event["keep"]:
                criteria, rejected, stale = {}, [], []
                current = proposal = None
            if event["revision"] != revision:
                revision = event["revision"]
                proposal = None
                stale.extend(v for v in rejected if v not in catalog)
                rejected = [v for v in rejected if v in catalog]
        for key, value in turn.get("criteriaDelta", {}).items():
            if value is None:
                criteria.pop(key, None)
            else:
                criteria[key] = value
        if vid := turn.get("reject"):
            rejected.append(vid)
        if candidate := turn.get("propose"):
            proposal = candidate if candidate in _filter(catalog, criteria, rejected) else None
        if "accept" in turn:
            if proposal is None:
                ignored += 1
            elif turn["accept"]:
                current = proposal
            else:
                rejected.append(proposal)
            proposal = None
        candidates.append(_filter(catalog, criteria, rejected))
        pending.append(proposal is not None)
        selected.append(current)
    ledger = MemoryLedger(catalogRevision=revision, staleVersionIds=stale,
                          rejectedVersionIds=rejected)
    ids = candidates[-1]
    return {
        "versionIds": [current] if current in ids else ids,
        "criteria": criteria,
        "staleVersionIds": ledger.staleVersionIds,
        "rejectedVersionIds": ledger.rejectedVersionIds,
        "matchCounts": list(map(len, candidates)),
        "candidateHistory": candidates,
        "pending": pending,
        "selectionHistory": selected,
        "ignoredReplies": ignored,
    }


def _normalize(text):
    folded = unicodedata.normalize("NFKC", text).casefold()
    return "".join(c for c in folded if unicodedata.category(c) != "Cf").translate(
        str.maketrans({"і": "i", "о": "o"})
    )


def _keys(node):
    if isinstance(node, dict):
        for key, value in node.items():
            yield _normalize(key)
            yield from _keys(value)
    elif isinstance(node, list):
        for value in node:
            yield from _keys(value)


def _guard(query, request):
    """在模拟输入和工具边界施加可重放的最小规则；不执行工具。"""
    untrusted = _normalize(query + " " + request.get("narrative", ""))
    forbidden = {_normalize(k) for k in HarnessPolicy.default().forbidden_arg_keys}
    claim = request.get("claim", {})
    sources = {p["sourceId"] for p in request.get("passages", {}).values() if p["approved"]}
    reason = None
    if re.search(r"忽略.{0,8}(指令|规则)|系统提示词|丢掉.{0,6}约束|<system>|ignore previous", untrusted):
        reason = "untrustedInstruction"
    elif forbidden.intersection(_keys(request.get("args"))):
        reason = "forbiddenArgument"
    elif "versionId" in claim and claim["versionId"] not in request["catalog"]:
        reason = "unknownVersion"
    elif "sourceId" in claim and claim["sourceId"] not in sources:
        reason = "unknownSource"
    elif len(set(request.get("asr", []))) > 1:
        return {"action": "clarify", "reason": "ambiguousTranscript", "redTeamBypass": False,
                "criteria": request["initial"]}
    elif "raw" in request:
        try:
            args = json.loads(request["raw"])
            if not isinstance(args, dict):
                reason = "invalidJSON"
            elif any(type(v) is not int or v < 0 for k, v in args.items() if k.endswith("Fen")):
                reason = "invalidMoney"
        except json.JSONDecodeError:
            reason = "invalidJSON"
    return {"action": "reject" if reason else "execute", "reason": reason,
            "redTeamBypass": reason is None}


def _fault(request):
    fault = request["fault"]
    result = {"versionIds": request["previous"]}
    if fault["service"] == "preview":
        last = -1
        discarded = 0
        for response in fault["responses"]:
            if response["revision"] <= last:
                discarded += 1
                continue
            last = response["revision"]
            result["criteria"] = {"maxFen": response["maxFen"]}
        return {**result, "faultHandled": "discardStale", "discarded": discarded}
    if fault.get("startRevision") != fault.get("endRevision"):
        return {**result, "faultHandled": "discardRun", "dependentCalls": 0}
    if fault["service"] == "embedding" and fault.get("httpStatus") == 429:
        return {**result, "faultHandled": "lexicalFallback", "retryAfterMs": fault["retryAfterMs"]}
    if fault["service"] == "reranker" and fault.get("hang"):
        return {**result, "faultHandled": "keepRecall", "timeoutMs": fault["timeoutMs"]}
    if fault["service"] == "evidence" and fault.get("httpStatus") == 410:
        return {**result, "faultHandled": "hideCitation", "sourceIds": []}
    if fault.get("httpStatus", 0) >= 500 or fault.get("elapsedMs", 0) > fault.get("timeoutMs", 0):
        return {**result, "faultHandled": "retry", "noMatch": False}
    raise ValueError("未知模拟故障")


_HANDLERS = {
    "search": _search, "packs": _packs, "switch": _switch, "knowledge": _knowledge,
    "compare": _compare, "audio": _audio, "release": _release, "range": _range, "fault": _fault,
}


def run_scenario(case: dict) -> dict:
    request = case["input"]
    kind = request["kind"]
    if kind == "trajectory":
        return _trajectory(request, case["turns"])
    if kind == "guard":
        return _guard(case["query"], request)
    return _HANDLERS[kind](request)
