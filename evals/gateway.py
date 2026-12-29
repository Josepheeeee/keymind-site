"""可选的 Wave 2 评测网关适配器。只发一次 HTTPS POST，不跟随跳转，不自动重试。"""

import json
import os
from http.client import HTTPSConnection
from urllib.parse import urlsplit

from .checkpoint import digest
from .preflight import encoded, estimate, money, count
from .product_recall.check_ood_leakage import _unique_keys

# 只交付环境快照和用户原话，禁止把判分标签或参考语义解析传给模型。
_FIXTURES = {
    "catalog", "passages", "initial", "handpicked", "current", "playing", "pair",
    "memory", "previous", "fault", "narrative", "args", "claim", "asr", "raw", "candidates",
}


def live_input(case):
    result = {"input": {k: v for k, v in case.get("input", {}).items() if k in _FIXTURES}}
    if "turns" in case:
        result["turns"] = [{k: v for k, v in turn.items() if k in ("query", "hydrate")}
                           for turn in case["turns"]]
    else:
        result["query"] = case["query"]
    if "rerankDocs" in case:
        result["rerankDocs"] = case["rerankDocs"]
    return result


class EvalGateway:
    def __init__(self, url, model, revision, pricing, run_key):
        self.url = urlsplit(url)
        if (self.url.scheme != "https" or not self.url.hostname or self.url.username is not None
                or self.url.query or self.url.fragment):
            raise ValueError("只允许不含凭证、查询串和片段的 HTTPS 评测网关")
        self.model, self.revision = model, revision
        self.pricing, self.run_key = pricing, run_key

    def __call__(self, case):
        plan = estimate(case, self.pricing)
        headers = {"Content-Type": "application/json", "Idempotency-Key": digest([self.run_key, case])}
        if token := os.getenv("KEYMIND_EVAL_TOKEN"):
            headers["Authorization"] = f"Bearer {token}"
        limits = dict(requests=plan.requests, inputTokens=plan.inputs, outputTokens=plan.outputs,
                      costRmb=float(plan.cost), maxRerankChars=350)
        payload = encoded(dict(modelId=self.model, catalogRevision=self.revision,
                               limits=limits, stimulus=live_input(case)))
        conn = HTTPSConnection(self.url.hostname, self.url.port, timeout=60)
        try:
            conn.request("POST", self.url.path or "/", payload, headers)
            response = conn.getresponse()
            if response.status != 200:
                return {"httpStatus": response.status, "httpError": True}
            result = json.loads(response.read(1_048_576), object_pairs_hook=_unique_keys)
        finally:
            conn.close()
        usage = result.get("usage", {})
        if (result.get("modelId") != self.model or result.get("catalogRevision") != self.revision
                or result.get("limitsEnforced") is not True
                or count(usage["requests"]) > plan.requests
                or count(usage["inputTokens"]) > plan.inputs
                or count(usage["outputTokens"]) > plan.outputs
                or money(usage["costRmb"]) > plan.cost):
            return {**result, "errorCode": "gatewayContract"}
        return result
