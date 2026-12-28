"""python -m docs.experiments.E19.evaluate。默认虚拟时钟，显式 --live 才联网。"""

import argparse
import asyncio
import json
import math
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from statistics import mean
from time import perf_counter

from .parsers import GROUPS, PROVIDERS, LiveClient, MockClient, SemanticParser, aligned
from .scheduler import Clock, SkydiveSemanticScheduler
from .schema import SCHEMA_REGISTRY
from .schema_retriever import SchemaRetriever, build_scaled_registry

HERE = Path(__file__).resolve().parent
RUNS = HERE.parents[2] / ".local/experiments/E19/runs"
MOCK_MS = 120


class ReplayClock:
    """离线只推进到下一个定时器或 ASR 帧。防抖与模拟服务调用使用同一时间轴。"""

    def __init__(self):
        self.ms = 0
        self.waiters = []

    def now(self):
        return self.ms

    async def sleep(self, seconds):
        wake = asyncio.get_running_loop().create_future()
        self.waiters.append((self.ms + 1000 * seconds, wake))
        await wake

    async def advance(self, target=math.inf):
        await asyncio.sleep(0)
        while self.waiters:
            at, wake = min(self.waiters, key=lambda entry: entry[0])
            if at > target:
                break
            self.waiters.remove((at, wake))
            if not wake.done():
                self.ms = at
                wake.set_result(None)
                await asyncio.sleep(0)
        if math.isfinite(target):
            self.ms = target


def load_cases():
    return json.loads((HERE / "benchmark.json").read_text(encoding="utf-8"))


def frames_for(case):
    if "frames" in case:
        return case["frames"]
    return [
        {"segmentId": 0, "revision": 1, "text": case["text"], "timestampMs": 0, "isFinal": True}
    ]


def schema_probe(case, transcript, retriever):
    """独立探针覆盖全部题目，包括规则直达和填充词。选完字段后才读取标注。"""
    selection = retriever.retrieve(
        case["category"], transcript, case.get("baseCriteria"), case.get("lockedFields", ())
    )
    targets = set()
    for key in ("expected", "expectedPatch", "inferred", "clears", "baseCriteria", "lockedFields"):
        targets.update(case.get(key, ()))
    return {
        "fields": list(selection.schema.fields),
        "expectedFields": sorted(targets),
        "missingFields": sorted(targets.difference(selection.schema.fields)),
        "retrievalMs": selection.retrievalMs,
        "bypassed": selection.bypassed,
    }


def average(requests, key):
    return round(mean(r[key] for r in requests), 3) if requests else None


async def replay(case, group, client=None, *, stream=True, retriever=None):
    live = client is not None
    clock = Clock() if live else ReplayClock()
    if retriever is None:
        retriever = SchemaRetriever(SCHEMA_REGISTRY)
    parser = SemanticParser(
        SCHEMA_REGISTRY[case["category"]],
        group,
        client or MockClient(clock.sleep, MOCK_MS),
        now=clock.now,
        retriever=retriever,
        stream=stream,
    )
    events = []

    def collect(job, result, stage, elapsed):
        events.append(
            dict(
                revision=job.revision,
                criteriaRevision=job.criteriaRevision,
                isFinal=job.final,
                stage=stage,
                elapsedMs=elapsed,
                text=job.text,
                **asdict(result),
            )
        )

    scheduler = SkydiveSemanticScheduler(
        parser,
        clock=clock,
        on_result=collect,
        baseCriteria=case.get("baseCriteria"),
        lockedFields=case.get("lockedFields", ()),
    )
    frames = frames_for(case)
    start = clock.now()
    for frame in frames:
        at = frame["timestampMs"] - frames[0]["timestampMs"]
        if live:
            await clock.sleep(max(0, start + at - clock.now()) / 1000)
        else:
            await clock.advance(at)
        await scheduler.submit(frame)
    if not live:
        await clock.advance()
    result = await scheduler.drain()
    probe = schema_probe(case, scheduler.transcript, retriever)
    telemetry = scheduler.telemetry | {
        "schemaRecallAtK": not probe["missingFields"],
        "retrievalMs": probe["retrievalMs"],
        "activeFieldCount": average(parser.requests, "activeFieldCount"),
        "promptBytes": average(parser.requests, "promptBytes"),
    }
    return {
        "id": case["id"],
        "category": case["category"],
        "tags": case["tags"],
        "text": scheduler.transcript,
        "criteria": scheduler.criteria,
        "criteriaPatch": result.criteria,
        "highlights": result.highlights,
        "ambiguities": result.ambiguities,
        "schemaProbe": probe,
        "requests": parser.requests,
        "telemetry": telemetry,
        "errors": scheduler.errors,
        "spanAudit": parser.audit,
        "events": events,
    }


def score(case, row):
    """仅在回放结束后接触标注。不能用缺少字段冒充一次主动清除。"""
    inferred = set(case.get("inferred", ()))
    locked = set(case.get("lockedFields", ()))
    base = case.get("baseCriteria", {})
    target = {k: v for k, v in case["expected"].items() if k not in locked and base.get(k) != v}
    target.update(case.get("expectedPatch", {}))
    target.update(dict.fromkeys(case.get("clears", ())))
    patch = row["criteriaPatch"]
    sources = {key: {m["source"] for m in row["highlights"] if m["field"] == key} for key in patch}
    gold = {k: v for k, v in target.items() if k not in inferred}
    explicit = {k: v for k, v in patch.items() if "explicit" in sources[k]}
    correct = sum(k in gold and gold[k] == v for k, v in explicit.items())
    matches = {k for k in inferred if k in patch and target[k] == patch[k]}
    tagged = {k for k in patch if sources[k] == {"inferred"}}
    marks = [(e["text"], m) for e in row["events"] for m in e["highlights"]]
    exact = sum(aligned(text, m) for text, m in marks)
    triggered = bool(row["telemetry"]["llmCalls"] or row["telemetry"]["ruleHits"] or marks)
    correct_criteria = row["criteria"] == case["expected"]
    passed = (
        correct_criteria
        and patch == target
        and all(sources[k] == ({"inferred"} if k in inferred else {"explicit"}) for k in patch)
        and exact == len(marks)
        and not row["errors"]
        and not ("filler" in case["tags"] and triggered)
    )
    return {
        "passed": passed,
        "criteriaCorrect": correct_criteria,
        "explicitTP": correct,
        "predicted": len(explicit),
        "gold": len(gold),
        "explicitExact": explicit == gold,
        "vagueHit": bool(inferred) and matches == inferred,
        "inferredCorrect": len(matches & tagged),
        "inferredTotal": len(inferred | tagged),
        "aligned": exact,
        "spans": len(marks),
        "triggered": triggered,
    }


def ratio(hits, n):
    return {"hits": hits, "n": n, "rate": round(hits / n, 6) if n else None}


def distribution(values):
    values = sorted(v for v in values if v is not None)

    def rank(q):
        return values[math.ceil(q * len(values)) - 1] if values else None

    return {"n": len(values), "p50": rank(0.5), "p95": rank(0.95)}


def summarize(rows):
    def count(key, section="score"):
        return sum(r[section][key] for r in rows)

    def subset(eligible, metric="passed"):
        selected = [r for r in rows if eligible(r)]
        return ratio(sum(r["score"][metric] for r in selected), len(selected))

    def latency(key):
        return distribution(r["telemetry"][key] for r in rows)

    requests = [req for r in rows for req in r["requests"]]
    labeled = [r for r in rows if r["schemaProbe"]["expectedFields"]]
    totals = {
        k: count(k, "telemetry")
        for k in (
            "llmCalls",
            "abortedCalls",
            "ruleHits",
            "staleDrops",
            "coalesced",
            "timeouts",
            "promptTokens",
            "completionTokens",
            "totalTokens",
        )
    }
    return dict(
        passed=ratio(count("passed"), len(rows)),
        criteriaAccuracy=ratio(count("criteriaCorrect"), len(rows)),
        explicitF1=ratio(2 * count("explicitTP"), count("predicted") + count("gold")),
        explicitExact=subset(lambda r: r["score"]["gold"] > 0, "explicitExact"),
        negation=subset(lambda r: "negation" in r["tags"]),
        revision=subset(lambda r: "revision" in r["tags"]),
        vague=subset(lambda r: "vague" in r["tags"], "vagueHit"),
        inferred=ratio(count("inferredCorrect"), count("inferredTotal")),
        alignment=ratio(count("aligned"), count("spans")),
        rawAlignment=ratio(count("exact", "spanAudit"), count("raw", "spanAudit")),
        repaired=count("repaired", "spanAudit"),
        rejected=count("rejected", "spanAudit"),
        rejectedFields=count("rejectedFields", "spanAudit"),
        malformed=count("malformed", "spanAudit"),
        mouse=subset(lambda r: r["category"] == "mouse"),
        mouseCriteria=subset(lambda r: r["category"] == "mouse", "criteriaCorrect"),
        fillerFalseTrigger=subset(lambda r: "filler" in r["tags"], "triggered"),
        schemaRecallAtK=ratio(count("schemaRecallAtK", "telemetry"), len(rows)),
        schemaRecallNonempty=ratio(
            sum(r["telemetry"]["schemaRecallAtK"] for r in labeled), len(labeled)
        ),
        retrievalMs=latency("retrievalMs"),
        requestRetrievalMs=distribution(r["retrievalMs"] for r in requests),
        avgActiveFieldCount=average(requests, "activeFieldCount"),
        maxActiveFieldCount=max((r["activeFieldCount"] for r in requests), default=None),
        avgPromptBytes=average(requests, "promptBytes"),
        firstUsefulMs=latency("firstUsefulMs"),
        firstSemanticMs=latency("firstSemanticMs"),
        finalToResultMs=latency("finalToResultMs"),
        avgCalls=round(totals["llmCalls"] / len(rows), 3),
        errors=sum(len(r["errors"]) for r in rows),
        **totals,
    )


def markdown(report):
    def fmt(value):
        if value is None:
            return "—"
        if not isinstance(value, dict):
            return str(value)
        if "rate" in value:
            return f"{value['rate']:.1%} ({value['hits']}/{value['n']})" if value["n"] else "—"
        if not value["n"]:
            return "—"
        return f"{value['p50']:.3f} / {value['p95']:.3f} ({value['n']})"

    groups = report["groups"]
    mode = (
        "线上 " + report["provider"] + " / " + report["model"]
        if report["live"]
        else f"离线桩，虚拟服务耗时 {MOCK_MS} ms，规则耗时按 0 ms，token 按字节估算"
    )
    lines = [
        "# E19 v2 语义回放",
        "",
        mode,
        "",
        (
            f"{'流式' if report['stream'] else '非流式'}，全库 {report['totalFields']} 字段，"
            f"动态槽 K={report['topK']}，建库和索引耗时 {report['indexBuildMs']} ms。"
        ),
        "",
        "| 指标 | " + " | ".join(groups) + " |",
        "|---|" + "---:|" * len(groups),
    ]
    labels = {
        "passed": "整例通过",
        "criteriaAccuracy": "实际条件正确率",
        "explicitF1": "显式微 F1",
        "explicitExact": "显式完全匹配",
        "negation": "否定",
        "revision": "改口与修订",
        "vague": "模糊映射命中",
        "inferred": "推断值与来源",
        "alignment": "已发高亮原文对齐",
        "rawAlignment": "直接定位占比",
        "repaired": "重复原词取末次",
        "rejected": "拒绝高亮",
        "rejectedFields": "拒绝字段",
        "malformed": "跳过的异常行",
        "mouse": "零代码鼠标",
        "mouseCriteria": "鼠标实际条件正确率",
        "fillerFalseTrigger": "填充误触发 ↓",
        "schemaRecallAtK": f"Schema Recall@{report['topK']}（全例）",
        "schemaRecallNonempty": "Schema 召回（非空标注）",
        "retrievalMs": "Schema 召回 P50/P95 ms (n)",
        "requestRetrievalMs": "实际请求召回 P50/P95 ms (n)",
        "avgActiveFieldCount": "平均送模字段数",
        "maxActiveFieldCount": "最多送模字段数",
        "avgPromptBytes": "平均提示字节数",
        "firstUsefulMs": "首次有效 P50 / P95 ms (n)",
        "firstSemanticMs": "首语义字段 P50/P95 ms (n)",
        "finalToResultMs": "定稿至结果 P50/P95 ms (n)",
        "avgCalls": "每例平均模型调用",
        "llmCalls": "模型调用",
        "abortedCalls": "取消调用",
        "staleDrops": "迟到丢弃",
        "ruleHits": "规则命中帧",
        "promptTokens": "输入 token",
        "completionTokens": "输出 token",
        "totalTokens": "总 Token",
        "timeouts": "超时数",
        "errors": "错误数（含超时）",
    }
    for key, label in labels.items():
        lines.append(
            "| "
            + label
            + " | "
            + " | ".join(fmt(g["summary"][key]) for g in groups.values())
            + " |"
        )
    lines.extend(
        [
            "",
            "实际条件只核对生效全集。F1 括号为 2TP / (预测数 + 标注数)。横线表示无样本。",
            "Schema 召回在回放后逐例独立测量，要求末版全文的所有标注字段均入选。",
            "小品类旁路保留全量。送模字段和字节按实际发起的请求平均，含中途取消。",
            "线上仅累计已返回的用量，未报用量或取消的请求仍可能计费。",
            "",
        ]
    )
    replays = [
        (name, r) for name, group in groups.items() for r in group["cases"] if "replay" in r["tags"]
    ]
    if replays:
        lines.extend(
            [
                "| 录音轨迹 | 组别 | 整例 | 首次有效 ms | 首语义字段 ms | 定稿至结果 ms | 调用 / 取消 |",
                "|---|---|---|---:|---:|---:|---:|",
            ]
        )
        for name, row in replays:
            stats = row["telemetry"]
            lines.append(
                f"| {row['id']} | {name} | {'通过' if row['score']['passed'] else '未通过'} | "
                f"{fmt(stats['firstUsefulMs'])} | {fmt(stats['firstSemanticMs'])} | "
                f"{fmt(stats['finalToResultMs'])} | "
                f"{stats['llmCalls']} / {stats['abortedCalls']} |"
            )
        lines.append("")
    for name, group in groups.items():
        failed = [r["id"] for r in group["cases"] if not r["score"]["passed"]]
        lines.append(f"- {name} 未通过 " + ("、".join(failed) or "无"))
    return "\n".join(lines) + "\n"


async def evaluate(cases, groups, client=None, *, stream=True, schema_scale=0, top_k=18):
    started = perf_counter()
    registry = build_scaled_registry(schema_scale) if schema_scale else SCHEMA_REGISTRY
    retriever = SchemaRetriever(registry, top_k=top_k, force=bool(schema_scale))
    report = {
        "indexBuildMs": round((perf_counter() - started) * 1000, 3),
        "totalFields": sum(len(s.fields) for s in registry.values()),
        "categoryFieldCounts": {name: len(s.fields) for name, s in registry.items()},
        "schemaScale": schema_scale,
        "topK": top_k,
        "stream": stream,
        "live": client is not None,
        "provider": client.provider if client else "mock",
        "model": client.model if client else "schema-simulator",
        "groups": {},
    }
    for group in groups:
        rows = []
        for case in cases:
            row = await replay(case, group, client, stream=stream, retriever=retriever)
            row["score"] = score(case, row)
            rows.append(row)
        report["groups"][group] = {"summary": summarize(rows), "cases": rows}
    return report


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--live", action="store_true")
    cli.add_argument(
        "--provider", choices=PROVIDERS, help="默认 DeepSeek，指定 Qwen 系列时默认百炼"
    )
    cli.add_argument("--base-url")
    cli.add_argument("--model")
    cli.add_argument("--api-key-env")
    cli.add_argument(
        "--stream",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="流式接收 NDJSON（默认开启）",
    )
    cli.add_argument(
        "--schema-scale",
        type=int,
        choices=(0, 1000, 10000),
        default=0,
        help="全库字段数，0 为原生 Schema",
    )
    cli.add_argument("--top-k", type=int, default=18, help="动态槽字段上限，默认 18")
    cli.add_argument("--provisional-timeout", type=float, default=2.5, help="试探请求时限（秒）")
    cli.add_argument("--final-timeout", type=float, default=5.0, help="定稿请求时限（秒）")
    cli.add_argument("--groups", "--group", default="all", help="all 或逗号分隔的实验组名")
    cli.add_argument("--cases")
    cli.add_argument("--out-dir", type=Path)
    args = cli.parse_args()
    if not args.provider:
        args.provider = "dashscope" if (args.model or "").startswith("qwen-") else "deepseek"
    if args.top_k <= 0:
        cli.error("--top-k 必须是正整数")
    if not all(0 < t < math.inf for t in (args.provisional_timeout, args.final_timeout)):
        cli.error("--provisional-timeout 和 --final-timeout 必须是有限正数")
    groups = list(dict.fromkeys(g.strip() for g in args.groups.split(",")))
    if groups == ["all"]:
        groups = list(GROUPS)
    if set(groups) - set(GROUPS):
        cli.error("未知实验组，可选 " + ",".join(GROUPS))
    cases = load_cases()
    if args.cases is not None:
        selected = {s.strip() for s in args.cases.split(",")}
        missing = selected - {c["id"] for c in cases}
        if missing:
            cli.error("未知用例 " + ",".join(sorted(missing)))
        cases = [c for c in cases if c["id"] in selected]

    async def run():
        client = None
        if args.live:
            try:
                client = LiveClient(
                    args.provider,
                    args.base_url,
                    args.model,
                    args.api_key_env,
                    provisional_timeout=args.provisional_timeout,
                    final_timeout=args.final_timeout,
                )
            except ValueError as exc:
                cli.error(str(exc))
        try:
            report = await evaluate(
                cases,
                groups,
                client,
                stream=args.stream,
                schema_scale=args.schema_scale,
                top_k=args.top_k,
            )
            if client:
                report["provisionalTimeout"] = args.provisional_timeout
                report["finalTimeout"] = args.final_timeout
            return report
        finally:
            if client:
                await client.aclose()

    report = asyncio.run(run())
    out = args.out_dir or RUNS / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    out.mkdir(exist_ok=True, parents=True)
    summary = markdown(report)
    (out / "report.md").write_text(summary, encoding="utf-8")
    (out / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(summary, "\n报告目录", out)
    return int(any(g["summary"]["errors"] for g in report["groups"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
