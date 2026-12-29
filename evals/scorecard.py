"""统一分数卡。分母只包含已完成的题目，计划数与中止原因单列。"""

import json
import math
from collections import Counter
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path

from .checkpoint import atomic_write
from .judge import REDLINES
from .preflight import SPLITS, money
from .taxonomy import summarize_failures


def _counts(rows):
    passed = sum(r["passed"] for r in rows)
    return {"total": len(rows), "passed": passed,
            "passRate": passed / len(rows) if rows else None}


def usage(rows):
    return {
        "requests": sum(r["requests"] for r in rows),
        "inputTokens": sum(r["inputTokens"] for r in rows),
        "outputTokens": sum(r["outputTokens"] for r in rows),
        "tokens": sum(r["inputTokens"] + r["outputTokens"] for r in rows),
        "costRmb": float(sum((money(r["costRmb"]) for r in rows), Decimal(0))),
        "degradedCount": sum(r["degraded"] for r in rows),
        "unknownUsageCount": sum(r.get("usageUnknown", False) for r in rows),
    }


def _latencies(rows):
    times = sorted(r["latencyMs"] for r in rows)
    return {f"p{p}Ms": times[math.ceil(len(times) * p / 100) - 1] if times else None
            for p in (50, 95, 99)}


@dataclass(frozen=True)
class Scorecard:
    gitSha: str
    catalogRevision: str
    modelId: str
    mode: str
    dimensions: dict
    redlines: dict
    failureTaxonomy: dict
    costSummary: dict
    latencySummary: dict
    status: str
    stopReason: str | None
    preflight: dict
    datasetHash: str

    @classmethod
    def build(cls, *, git_sha, catalog_revision, model_id, mode, cases, rows,
              preflight, dataset_hash, stop_reason=None):
        dimensions = {}
        for dimension, planned in Counter(c["dimension"] for c in cases).items():
            results = [r for r in rows if r["dimension"] == dimension]
            splits = {s: _counts([r for r in results if r["split"] == s]) for s in SPLITS}
            dimensions[dimension] = dict(_counts(results), planned=planned, splits=splits)
        redlines = {k: sum(k in r["failures"] for r in rows) for k in REDLINES}
        failures = summarize_failures(r for r in rows if not r["passed"])
        status = "planned" if mode == "dry-run" else "complete"
        if stop_reason or (mode != "dry-run" and len(rows) != len(cases)):
            status = "aborted"
        return cls(git_sha, catalog_revision, model_id, mode, dimensions, redlines,
                   failures, usage(rows), _latencies(rows), status, stop_reason,
                   preflight, dataset_hash)

    def write(self, path):
        data = json.dumps(asdict(self), ensure_ascii=False, indent=2, allow_nan=False)
        atomic_write(Path(path), (data + "\n").encode("utf-8"))
