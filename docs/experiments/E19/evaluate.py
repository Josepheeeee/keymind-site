"""python -m docs.experiments.E19.evaluate。默认虚拟时钟，显式 --live 才联网。"""

import argparse
import asyncio
import json
import math
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .parsers import GROUPS, PROVIDERS, LiveClient, MockClient, SemanticParser, aligned
from .scheduler import Clock, SkydiveSemanticScheduler
from .schema import SCHEMA_REGISTRY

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


async def replay(case, group, client=None):
    live = client is not None
    clock = Clock() if live else ReplayClock()
    parser = SemanticParser(
        SCHEMA_REGISTRY[case["category"]],
        group,
        client or MockClient(clock.sleep, MOCK_MS),
        now=clock.now,
    )
    events = []

    def collect(job, result, stage, elapsed):
        events.append(
            dict(
                revision=job.revision,
                criteriaRevision=job.criteriaRevision,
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
    return {
        "id": case["id"],
        "category": case["category"],
        "tags": case["tags"],
        "text": scheduler.transcript,
        "criteria": scheduler.criteria,
        "criteriaPatch": result.criteria,
        "highlights": result.highlights,
        "ambiguities": result.ambiguities,
        "telemetry": scheduler.telemetry,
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
    passed = (
        row["criteria"] == case["expected"]
        and patch == target
        and all(sources[k] == ({"inferred"} if k in inferred else {"explicit"}) for k in patch)
        and exact == len(marks)
        and not row["errors"]
        and not ("filler" in case["tags"] and triggered)
    )
    return {
        "passed": passed,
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


def distribution(rows, key):
    values = sorted(r["telemetry"][key] for r in rows if r["telemetry"][key] is not None)

    def rank(q):
        return values[math.ceil(q * len(values)) - 1] if values else None

    return {"n": len(values), "p50": rank(0.5), "p95": rank(0.95)}


def summarize(rows):
    def count(key, section="score"):
        return sum(r[section][key] for r in rows)

    def subset(eligible, metric="passed"):
        selected = [r for r in rows if eligible(r)]
        return ratio(sum(r["score"][metric] for r in selected), len(selected))

    totals = {
        k: count(k, "telemetry")
        for k in (
            "llmCalls",
            "abortedCalls",
            "ruleHits",
            "staleDrops",
            "coalesced",
            "promptTokens",
            "completionTokens",
            "totalTokens",
        )
    }
    return dict(
        passed=ratio(count("passed"), len(rows)),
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
        mouse=subset(lambda r: r["category"] == "mouse"),
        fillerFalseTrigger=subset(lambda r: "filler" in r["tags"], "triggered"),
        firstUsefulMs=distribution(rows, "firstUsefulMs"),
        finalToResultMs=distribution(rows, "finalToResultMs"),
        avgCalls=round(totals["llmCalls"] / len(rows), 3),
        errors=sum(len(r["errors"]) for r in rows),
        **totals,
    )


def markdown(report):
    def fmt(value):
        if not isinstance(value, dict):
            return str(value)
        if "rate" in value:
            return f"{value['rate']:.1%} ({value['hits']}/{value['n']})" if value["n"] else "—"
        if not value["n"]:
            return "—"
        return f"{value['p50']} / {value['p95']} ({value['n']})"

    groups = report["groups"]
    mode = (
        "线上 " + report["provider"] + " / " + report["model"]
        if report["live"]
        else f"离线桩，虚拟服务耗时 {MOCK_MS} ms，规则耗时按 0 ms，token 按字节估算"
    )
    lines = [
        "# E19 语义回放",
        "",
        mode,
        "",
        "| 指标 | " + " | ".join(groups) + " |",
        "|---|" + "---:|" * len(groups),
    ]
    labels = {
        "passed": "整例通过",
        "explicitF1": "显式字段微 F1",
        "explicitExact": "显式完全匹配",
        "negation": "否定",
        "revision": "改口与修订",
        "vague": "模糊映射命中",
        "inferred": "推断值与来源",
        "alignment": "已发高亮原文对齐",
        "rawAlignment": "校验前原文对齐",
        "repaired": "唯一原词重定位",
        "rejected": "拒绝高亮",
        "rejectedFields": "拒绝字段",
        "mouse": "零代码鼠标",
        "fillerFalseTrigger": "填充误触发 ↓",
        "firstUsefulMs": "首次有效 P50 / P95 ms (n)",
        "finalToResultMs": "定稿至结果 P50 / P95 ms (n)",
        "avgCalls": "每例平均模型调用",
        "llmCalls": "模型调用",
        "abortedCalls": "取消调用",
        "staleDrops": "迟到丢弃",
        "ruleHits": "规则命中帧",
        "promptTokens": "输入 token",
        "completionTokens": "输出 token",
        "totalTokens": "总 token",
        "errors": "请求或格式错误",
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
        ["", "F1 括号为 2TP / (预测数 + 标注数)。横线表示无样本。取消请求可能仍计费。", ""]
    )
    replays = [
        (name, r) for name, group in groups.items() for r in group["cases"] if "replay" in r["tags"]
    ]
    if replays:
        lines.extend(
            [
                "| 录音轨迹 | 组别 | 整例 | 首次有效 ms | 定稿至结果 ms | 调用 / 取消 |",
                "|---|---|---|---:|---:|---:|",
            ]
        )
        for name, row in replays:
            stats = row["telemetry"]
            first, last = stats["firstUsefulMs"], stats["finalToResultMs"]
            lines.append(
                f"| {row['id']} | {name} | {'通过' if row['score']['passed'] else '未通过'} | "
                f"{first if first is not None else '—'} | {last if last is not None else '—'} | "
                f"{stats['llmCalls']} / {stats['abortedCalls']} |"
            )
        lines.append("")
    for name, group in groups.items():
        failed = [r["id"] for r in group["cases"] if not r["score"]["passed"]]
        lines.append(f"- {name} 未通过 " + ("、".join(failed) or "无"))
    return "\n".join(lines) + "\n"


async def evaluate(cases, groups, client=None):
    report = {
        "live": client is not None,
        "provider": client.provider if client else "mock",
        "model": client.model if client else "schema-simulator",
        "groups": {},
    }
    for group in groups:
        rows = []
        for case in cases:
            row = await replay(case, group, client)
            row["score"] = score(case, row)
            rows.append(row)
        report["groups"][group] = {"summary": summarize(rows), "cases": rows}
    return report


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--live", action="store_true")
    cli.add_argument("--provider", choices=PROVIDERS, default="deepseek")
    cli.add_argument("--base-url")
    cli.add_argument("--model")
    cli.add_argument("--api-key-env")
    cli.add_argument("--groups", default=",".join(GROUPS))
    cli.add_argument("--cases")
    cli.add_argument("--out-dir", type=Path)
    args = cli.parse_args()
    groups = list(dict.fromkeys(g.strip() for g in args.groups.split(",")))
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
                client = LiveClient(args.provider, args.base_url, args.model, args.api_key_env)
            except ValueError as exc:
                cli.error(str(exc))
        try:
            return await evaluate(cases, groups, client)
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
