"""E20 五路版本评测。默认仅在只读台账上拟合词法替身，显式 --live 才访问 API。"""

import argparse
import asyncio
import hashlib
import json
import math
import os
import sqlite3
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import AsyncExitStack, closing
from dataclasses import asdict
from pathlib import Path
from statistics import mean

import numpy as np

from backend.infrastructure.config import load_config
from backend.infrastructure.retrieval import Embeddings, Reranker, tokens
from evals.product_recall import check_ood_leakage as ood

from .query import QueryPlan
from .recall import ProductRecallEngine


TRACKS = {"B0": "rule", "B1": "bm25", "B2": "vector", "B3": "hybrid", "B3+R": "hybrid_rerank"}
LOCAL = Path(__file__).resolve().parents[2] / ".local/experimental_v3"


class OfflineEncoder:
    """仅对台账文档做 LSA。保留文档频率最高的 8000 词和前 128 个奇异方向。"""

    def __init__(self, documents):
        docs = list(dict.fromkeys(documents))
        df = Counter()
        for text in docs:
            df.update(dict.fromkeys(tokens(text), 1))
        self.vocab = {word: i for i, (word, _) in enumerate(df.most_common(8000))}
        self.idf = np.array([1 + math.log((1 + len(docs)) / (1 + df[w])) for w in self.vocab])
        matrix = np.stack([self._tfidf(text) for text in docs])
        # 对文档 Gram 矩阵做特征分解，避免对大词表求完整 SVD。
        values, left = np.linalg.eigh(matrix @ matrix.T)
        keep = np.flatnonzero(values > 1e-9)[-128:]
        self.basis = matrix.T @ (left[:, keep] / np.sqrt(values[keep]))
        self.vectors = dict(zip(docs, self._dense(matrix), strict=True))

    def _tfidf(self, text):
        counts = np.zeros(len(self.vocab))
        for word, freq in Counter(tokens(text)).items():
            if word in self.vocab:
                counts[self.vocab[word]] = 1 + math.log(freq)
        weighted = counts * self.idf
        return weighted / (np.linalg.norm(weighted) or 1.)

    def _dense(self, matrix):
        # 全 OOV 时保留正交兜底维度，与有词向量的余弦均为 0。
        projected = matrix @ self.basis
        return np.column_stack((projected, ~projected.any(axis=1))).tolist()

    async def encode(self, texts):
        return [self.vectors[text] if text in self.vectors else self._dense(self._tfidf(text)[None])[0]
                for text in texts]


class OfflineReranker:
    """Top-20 逐对计算去重词交集，按词长加权。相同分数保持融合次序。"""

    async def rank(self, query, documents, top_n):
        terms = set(tokens(query))

        def overlap(i):
            return sum(map(len, terms.intersection(tokens(documents[i]))))

        return sorted(range(len(documents)), key=overlap, reverse=True)[:top_n]


class _MeasuredEncoder:
    """引擎缺缓存时先批量编码文档，再编码一次 query。只记录批数。"""

    def __init__(self, client):
        self.client, self.model, self.calls = client, client.model, 0

    async def encode(self, texts):
        self.calls += 1
        return await self.client.encode(texts)


def ranking_metrics(ranked: list[str], grades: dict[str, int]) -> dict:
    """单题多正例 Recall，MRR 截至第十位，重复卡只在首次出现处计分。"""
    if not grades:
        return {}  # 拒答单独核算
    first = {}
    for rank, vid in enumerate(ranked[:10], 1):
        if vid in grades:
            first.setdefault(vid, rank)

    def gain(grade, rank):
        return (2 ** grade - 1) / math.log2(rank + 1)

    ideal = sorted(grades.values(), reverse=True)[:5]
    idcg = sum(gain(grade, rank) for rank, grade in enumerate(ideal, 1))
    dcg = sum(gain(grades[vid], rank) for vid, rank in first.items() if rank <= 5)
    return dict(recall_at_5=sum(rank <= 5 for rank in first.values()) / len(grades),
                recall_at_10=len(first) / len(grades),
                mrr=1 / min(first.values()) if first else 0., ndcg_at_5=dcg / idcg)


def rejection_accuracy(rejected: int, negatives: int):
    return rejected / negatives if negatives else None


def inspect_card(snapshot, case, card, actual_constraints=None):
    """按返回版本反查 SQL 快照，禁止用引擎自己的判定或返回参数替代标注。"""
    vid = card["version_id"]
    gold = case["expected_hard_constraints"]
    conflicts, missing = snapshot.check(vid, gold)
    actual = missing if actual_constraints is None else snapshot.check(vid, actual_constraints)[1]
    forbidden = any(row["version_id"] == vid for row in case["forbidden_versions"])
    version = snapshot.versions[vid]
    wrong_switch = False
    if forbidden and case["query_type"] == "switch_disambiguation":
        for target in case["relevant_versions"]:
            other = snapshot.versions[target["version_id"]]
            if (version["model_id"] == other["model_id"] and version["switch_name_norm"]
                    and other["switch_name_norm"] and version["switch_name_norm"] != other["switch_name_norm"]):
                wrong_switch = True

    warnings = card.get("unknown_warnings") or []
    basis = version["price_basis"]
    lenient = card.get("match_tier") == "lenient_unknown"

    def complete(keys):
        return bool(keys and lenient and basis and card.get("price_basis") == basis
                    and all(f"{key} 未知" in warnings for key in keys)
                    and (basis == "official_verified" or any(f"price_basis={basis}" in w for w in warnings)))

    return dict(violation=forbidden or bool(conflicts), forbidden=forbidden, conflicts=sorted(conflicts),
                contaminated=snapshot.contaminated(card), wrong_switch=wrong_switch,
                expected_unknown=sorted(missing), actual_unknown=sorted(actual),
                needs_warning=bool(missing or actual or lenient), annotated=complete(missing | actual),
                actual_needs_warning=bool(actual or lenient), actual_annotated=complete(actual))


async def _case(engine, snapshot, case, end_to_end, live_encoder=None):
    query, expected = case["query"], case["expected_hard_constraints"]
    elapsed = 0.
    if end_to_end:
        start = time.perf_counter()
        plan = await engine.parser.parse(query, "keyboard")
        elapsed = (time.perf_counter() - start) * 1000
    else:
        plan = QueryPlan(query, "keyboard", expected, [query])
    tracks = {}
    grades = {row["version_id"]: row["grade"] for row in case["relevant_versions"]}
    for label, mode in TRACKS.items():
        if live_encoder:
            live_encoder.calls = 0
        response = await engine.recall(plan, mode=mode, top_k=10)
        cache = None
        if mode not in ("rule", "bm25") and response.results:
            if not live_encoder:
                cache = "memory"
            elif not (response.degrade_reason or "").startswith("vector_"):
                cache = "cold" if live_encoder.calls > 1 else "disk"
        top10 = [card["version_id"] for card in response.results]
        checks = [inspect_card(snapshot, case, card, plan.hard_constraints) for card in response.results]
        tracks[label] = dict(top10=top10, checks=checks, latency_ms=response.latency_ms + elapsed,
                             degrade_reason=response.degrade_reason, cache=cache, checked=response.checked,
                             confirmed=response.hard_matched_total, unknown=response.unknown_passed_total,
                             **ranking_metrics(top10, grades))
    return dict(case, plan=asdict(plan), parser_ms=elapsed, tracks=tracks,
                parser_exact=plan.hard_constraints == expected if end_to_end else None)


def _timings(rows):
    times = sorted(r["latency_ms"] for r in rows)
    return {f"p{p}_ms": times[math.ceil(len(times) * p / 100) - 1] for p in (50, 95)}


def summarize(cases, label):
    rows = [c["tracks"][label] for c in cases]
    positives = [c["tracks"][label] for c in cases if not c["expect_reject"]]
    negatives = [c["tracks"][label] for c in cases if c["expect_reject"]]
    rejected = sum(not r["top10"] for r in negatives)
    checks = [check for row in rows for check in row["checks"]]
    metrics = {key: mean(r[key] for r in positives) if positives else None
               for key in ("recall_at_5", "recall_at_10", "mrr", "ndcg_at_5")}
    for key in ("violation", "forbidden", "contaminated", "wrong_switch"):
        metrics[key] = sum(c[key] for c in checks)
    metrics["sql_conflict"] = sum(bool(c["conflicts"]) for c in checks)
    for prefix in ("", "actual_"):
        unknown = [c for c in checks if c[prefix + "needs_warning"]]
        annotated = sum(c[prefix + "annotated"] for c in unknown)
        metrics[prefix + "unknown_cards"] = len(unknown)
        metrics[prefix + "annotated"] = annotated
        metrics[prefix + "annotation_rate"] = annotated / len(unknown) if unknown else None
    cache = {}
    for state in ("cold", "disk", "memory"):
        selected = [r for r in rows if r["cache"] == state]
        if selected:
            cache[state] = dict(count=len(selected), **_timings(selected))
    exact = [c["parser_exact"] for c in cases if c["parser_exact"] is not None]
    return dict(count=len(rows), positives=len(positives), negatives=len(negatives), rejected=rejected,
                rejection_accuracy=rejection_accuracy(rejected, len(negatives)),
                parser_accuracy=mean(exact) if exact else None, cards=len(checks),
                violation_rate=metrics["violation"] / len(checks) if checks else None,
                degraded=sum(bool(r["degrade_reason"]) for r in rows),
                cache=cache, **metrics, **_timings(rows))


def _connect(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


async def _batch(path, cases, end_to_end, encoder):
    engine = ProductRecallEngine(path, encoder=encoder, reranker=OfflineReranker(),
                                 cache_path=None, joint_feasibility=True)
    try:
        snapshot = ood.Snapshot(engine.db)
        return [await _case(engine, snapshot, case, end_to_end) for case in cases]
    finally:
        await engine.aclose()


def _offline_batch(args):
    return asyncio.run(_batch(*args))


async def _live(path, cases, end_to_end, metadata):
    load_config()
    async with AsyncExitStack() as stack:
        client = Embeddings.configured()
        if not client:
            raise ValueError("缺少 KEYMIND_EMBEDDING_MODEL 或对应密钥，未进行真实评测")
        stack.push_async_callback(client.aclose)
        ranker = Reranker.configured()
        if not ranker and os.getenv("DASHSCOPE_API_KEY"):
            model = os.getenv("KEYMIND_RERANK_MODEL", "gte-rerank-v2").strip() or "gte-rerank-v2"
            ranker = Reranker(Reranker.DASH, model, os.environ["DASHSCOPE_API_KEY"])
        if not ranker:
            raise ValueError("缺少真实重排配置，未进行真实评测")
        stack.push_async_callback(ranker.aclose)
        encoder = _MeasuredEncoder(client)
        engine = ProductRecallEngine(path, live=True, encoder=encoder, reranker=ranker,
                                     cache_path=LOCAL / "embeddings_cache.sqlite3", joint_feasibility=True)
        stack.push_async_callback(engine.aclose)
        preview = engine.parser.preview
        metadata.update(encoder=client.model, reranker=ranker.model,
                        parser=preview.model if end_to_end and preview.key and preview.model else None)
        snapshot = ood.Snapshot(engine.db)
        return [await _case(engine, snapshot, case, end_to_end, encoder) for case in cases]


def evaluate(path, split="all", *, live=False, end_to_end=False, workers=3):
    """预检整个冻结集。按题并行时每进程保留独立只读连接，同一题五路串行。"""
    splits = ("dev", "blind_test") if split == "all" else (split,)
    with closing(_connect(path)) as db:
        audit = ood.audit(db)
        cases = []
        for name in splits:
            filename = f"{name}.jsonl"
            data = (ood.DATA_DIR / filename).read_bytes()
            if hashlib.sha256(data).hexdigest() != audit["sha256"][filename]:
                raise ValueError(f"预检后文件被修改 {filename}")
            cases.extend(json.loads(line) for line in data.splitlines())
        metadata = dict(mode="live" if live else "offline", sha256=audit["sha256"],
                        engine_sha256_lf=audit["engine_sha256_lf"],
                        engine_matches_frozen_stage2a=audit["engine_matches_frozen_stage2a"],
                        plan="end_to_end_parse" if end_to_end else "use_expected_plan",
                        workers=1 if live else workers)
        if not live:
            start = time.perf_counter()
            encoder = OfflineEncoder(row[0] for row in db.execute("""
                SELECT doc_full_text FROM version_search_docs JOIN product_versions USING(version_id)
                WHERE category='keyboard' ORDER BY version_id"""))
            metadata.update(encoder="OfflineEncoder (TF-IDF + SVD)",
                            reranker="OfflineReranker (weighted overlap)",
                            fit_ms=(time.perf_counter() - start) * 1000)
    if live:
        results = asyncio.run(_live(path, cases, end_to_end, metadata))
    elif workers == 1:
        results = asyncio.run(_batch(path, cases, end_to_end, encoder))
    else:
        batches = [(path, cases[i::workers], end_to_end, encoder) for i in range(workers)]
        with ProcessPoolExecutor(max_workers=workers) as executor:
            by_id = {r["case_id"]: r for batch in executor.map(_offline_batch, batches) for r in batch}
        results = [by_id[c["case_id"]] for c in cases]

    groups = {name: [c for c in results if c["split"] == name] for name in splits}
    if "blind_test" in groups:
        groups["pure_scene_painpoint"] = [c for c in groups["blind_test"]
                                          if c["query_type"] == "pure_scene_painpoint"]
    summary = {name: {label: summarize(rows, label) for label in TRACKS} for name, rows in groups.items()}
    return dict(metadata=metadata, summary=summary, cases=results)


def _report(report):
    print(json.dumps(report["metadata"], ensure_ascii=False))

    def pct(n):
        return f"{n:.2%}" if n is not None else "—"

    for group, tracks in report["summary"].items():
        print(group, "解析精确匹配", pct(tracks["B0"]["parser_accuracy"]),
              "解析路径", dict(Counter(c["plan"]["parser_mode"] for c in report["cases"]
                                    if group in (c["split"], c["query_type"]))))
        print("路线 R@5 R@10 MRR NDCG@5 违规/总卡(率) SQL冲突 禁卡 错轴 证据污染 未知标注(综合/实传) 拒答(率) P50/P95ms 降级")
        for label, m in tracks.items():
            print(label, *(pct(m[k]) for k in ("recall_at_5", "recall_at_10", "mrr", "ndcg_at_5")),
                  f"{m['violation']}/{m['cards']}({pct(m['violation_rate'])})",
                  m["sql_conflict"], m["forbidden"], m["wrong_switch"], m["contaminated"],
                  pct(m["annotation_rate"]), pct(m["actual_annotation_rate"]),
                  f"{m['rejected']}/{m['negatives']}({pct(m['rejection_accuracy'])})",
                  f"{m['p50_ms']:.1f}/{m['p95_ms']:.1f}", m["degraded"])
            for state, stats in m["cache"].items():
                print(f"    {state} n={stats['count']} P50/P95={stats['p50_ms']:.1f}/{stats['p95_ms']:.1f}ms")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=LOCAL / "catalog_v3.db")
    parser.add_argument("--split", choices=("dev", "blind_test", "all"), default="all")
    providers = parser.add_mutually_exclusive_group()
    providers.add_argument("--live", action="store_true", help="显式调用真实向量和重排服务，可能计费")
    providers.add_argument("--offline", action="store_false", dest="live")
    plans = parser.add_mutually_exclusive_group()
    plans.add_argument("--end-to-end-parse", action="store_true", help="每题解析一次，五路计入同一次解析延迟")
    plans.add_argument("--use-expected-plan", action="store_false", dest="end_to_end_parse")
    parser.set_defaults(live=False, end_to_end_parse=False)
    parser.add_argument("--workers", type=int, default=3, help="离线并发进程数，单路计时可设为 1")
    parser.add_argument("--output", type=Path, default=os.getenv("KEYMIND_EVAL_OUTPUT") or None,
                        help="写入新 JSON 文件，含逐题计划、Top-10 和逐卡核验。也可设 KEYMIND_EVAL_OUTPUT")
    args = parser.parse_args(argv)
    if args.workers < 1:
        parser.error("--workers 必须为正数")
    if args.output and args.output.exists():
        parser.error("--output 已存在，请指定新文件")
    print("真实接口模式" if args.live else "离线替身 OfflineEncoder + OfflineReranker，不调用外部接口",
          "端到端解析" if args.end_to_end_parse else "标注硬条件", flush=True)
    try:
        report = evaluate(args.db, args.split, live=args.live, end_to_end=args.end_to_end_parse,
                          workers=args.workers)
        _report(report)
        if args.output:
            with args.output.open("x", encoding="utf8") as out:
                json.dump(report, out, ensure_ascii=False, indent=2, allow_nan=False)
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
