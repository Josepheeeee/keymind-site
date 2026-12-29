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
from .recall import ProductRecallEngine, _rerank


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


class _CachedReranker:
    """评测层可选重排盘缓存：以 (model, query_sha256, docs_sha256, top_n) 为键，仅缓存已验成功的排列。"""

    def __init__(self, ranker, cache_path: Path):
        self.ranker = ranker
        self.model = getattr(ranker, "model", None) or getattr(ranker, "model_name", None) or type(ranker).__name__
        self.path = Path(cache_path)
        self.hits = 0
        self.misses = 0

    @staticmethod
    def _key(query: str, documents: list[str], top_n: int) -> tuple[str, str]:
        q_hash = hashlib.sha256(query.encode("utf-8")).hexdigest()
        doc_digests = [hashlib.sha256(doc.encode("utf-8")).hexdigest() for doc in documents]
        d_hash = hashlib.sha256(json.dumps({"top_n": top_n, "docs": doc_digests}, separators=(",", ":")).encode("utf-8")).hexdigest()
        return q_hash, d_hash

    def _lookup(self, q_hash: str, d_hash: str) -> list[int] | None:
        if not self.path.exists():
            return None
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS rerank_cache(
                model TEXT, query_sha256 TEXT, docs_sha256 TEXT, order_json TEXT NOT NULL,
                PRIMARY KEY(model,query_sha256,docs_sha256))""")
            row = db.execute(
                "SELECT order_json FROM rerank_cache WHERE model=? AND query_sha256=? AND docs_sha256=?",
                (self.model, q_hash, d_hash),
            ).fetchone()
            return json.loads(row[0]) if row else None

    def _store(self, q_hash: str, d_hash: str, order: list[int]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS rerank_cache(
                model TEXT, query_sha256 TEXT, docs_sha256 TEXT, order_json TEXT NOT NULL,
                PRIMARY KEY(model,query_sha256,docs_sha256))""")
            db.execute(
                "INSERT OR REPLACE INTO rerank_cache VALUES (?,?,?,?)",
                (self.model, q_hash, d_hash, json.dumps(order, separators=(",", ":"))),
            )

    async def rank(self, query: str, documents: list[str], top_n: int) -> list[int]:
        q_hash, d_hash = self._key(query, documents, top_n)
        cached = await asyncio.to_thread(self._lookup, q_hash, d_hash)
        if cached is not None:
            self.hits += 1
            return cached
        self.misses += 1
        order = await _rerank(self.ranker, query, documents)
        await asyncio.to_thread(self._store, q_hash, d_hash, order)
        return order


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


def _load_baseline(path: Path | None) -> dict[str, dict]:
    if path is None:
        return {}
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    cases = payload.get("cases")
    if not isinstance(cases, list):
        raise ValueError(f"基线报告缺少 cases 列表：{path}")
    return {row["case_id"]: row for row in cases if isinstance(row, dict) and "case_id" in row}


def _reusable_track(row: dict, elapsed_delta: float = 0.0) -> dict:
    copied = dict(row)
    copied["cache"] = "reused"
    if elapsed_delta:
        copied["latency_ms"] = float(copied.get("latency_ms", 0.0)) + elapsed_delta
    return copied


async def _case(engine, snapshot, case, end_to_end, live_encoder=None, *,
                baseline_case: dict | None = None, recompute_rerank: bool = False,
                reuse_stats: Counter | None = None):
    query, expected = case["query"], case["expected_hard_constraints"]
    elapsed = 0.
    if end_to_end:
        start = time.perf_counter()
        plan = await engine.parser.parse(query, "keyboard")
        elapsed = (time.perf_counter() - start) * 1000
    else:
        plan = QueryPlan(query, "keyboard", expected, [query])
    grades = {row["version_id"]: row["grade"] for row in case["relevant_versions"]}

    if baseline_case is not None:
        prev_plan = baseline_case.get("plan") or {}
        same_constraints = prev_plan.get("hard_constraints") == plan.hard_constraints
        if same_constraints:
            b0 = await engine.recall(plan, mode="rule", top_k=10)
            if not b0.results:
                # 联合拒答新拦截的空池，无需再调用向量或重排。
                tracks = {
                    label: dict(
                        top10=[], checks=[], latency_ms=b0.latency_ms + elapsed,
                        degrade_reason=None, cache=None, checked=b0.checked,
                        confirmed=b0.hard_matched_total, unknown=b0.unknown_passed_total,
                        **ranking_metrics([], grades),
                    )
                    for label in TRACKS
                }
                if reuse_stats is not None:
                    reuse_stats["rejected_shortcircuit"] += 1
                return dict(case, plan=asdict(plan), parser_ms=elapsed, tracks=tracks,
                            parser_exact=plan.hard_constraints == expected if end_to_end else None)
            prev_tracks = baseline_case.get("tracks") or {}
            if set(TRACKS).issubset(prev_tracks):
                if not recompute_rerank:
                    tracks = {label: _reusable_track(prev_tracks[label]) for label in TRACKS}
                    if reuse_stats is not None:
                        reuse_stats["reused_all"] += 1
                    return dict(case, plan=asdict(plan), parser_ms=elapsed, tracks=tracks,
                                parser_exact=plan.hard_constraints == expected if end_to_end else None)
                tracks = {label: _reusable_track(prev_tracks[label]) for label in TRACKS if label != "B3+R"}
                if live_encoder:
                    live_encoder.calls = 0
                response = await engine.recall(plan, mode="hybrid_rerank", top_k=10)
                cache = None
                if response.results:
                    if not live_encoder:
                        cache = "memory"
                    elif not (response.degrade_reason or "").startswith("vector_"):
                        cache = "cold" if live_encoder.calls > 1 else "disk"
                top10 = [card["version_id"] for card in response.results]
                checks = [inspect_card(snapshot, case, card, plan.hard_constraints) for card in response.results]
                tracks["B3+R"] = dict(
                    top10=top10, checks=checks, latency_ms=response.latency_ms + elapsed,
                    degrade_reason=response.degrade_reason, cache=cache, checked=response.checked,
                    confirmed=response.hard_matched_total, unknown=response.unknown_passed_total,
                    **ranking_metrics(top10, grades),
                )
                if reuse_stats is not None:
                    reuse_stats["reused_with_rerank"] += 1
                return dict(case, plan=asdict(plan), parser_ms=elapsed, tracks=tracks,
                            parser_exact=plan.hard_constraints == expected if end_to_end else None)

    if reuse_stats is not None:
        reuse_stats["recomputed"] += 1
    tracks = {}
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
    for state in ("cold", "disk", "memory", "reused"):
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


async def _batch(path, cases, end_to_end, encoder, *, rerank_top_k=10, rerank_max_chars=500,
                 baseline=None, recompute_rerank=False, rerank_cache=None):
    ranker = OfflineReranker()
    if rerank_cache is not None:
        ranker = _CachedReranker(ranker, rerank_cache)
    engine = ProductRecallEngine(path, encoder=encoder, reranker=ranker,
                                 cache_path=None, joint_feasibility=True,
                                 rerank_top_k=rerank_top_k, rerank_max_chars=rerank_max_chars)
    try:
        snapshot = ood.Snapshot(engine.db)
        baseline = baseline or {}
        return [
            await _case(
                engine, snapshot, case, end_to_end,
                baseline_case=baseline.get(case["case_id"]),
                recompute_rerank=recompute_rerank,
            )
            for case in cases
        ]
    finally:
        await engine.aclose()


def _offline_batch(args):
    path, cases, end_to_end, encoder, rerank_top_k, rerank_max_chars, baseline, recompute_rerank, rerank_cache = args
    return asyncio.run(
        _batch(
            path, cases, end_to_end, encoder,
            rerank_top_k=rerank_top_k, rerank_max_chars=rerank_max_chars,
            baseline=baseline, recompute_rerank=recompute_rerank, rerank_cache=rerank_cache,
        )
    )


async def _live(path, cases, end_to_end, metadata, *, rerank_top_k=10, rerank_max_chars=500,
                baseline=None, recompute_rerank=False, rerank_cache=None):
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
        effective_ranker = _CachedReranker(ranker, rerank_cache) if rerank_cache is not None else ranker
        encoder = _MeasuredEncoder(client)
        engine = ProductRecallEngine(path, live=True, encoder=encoder, reranker=effective_ranker,
                                     cache_path=LOCAL / "embeddings_cache.sqlite3", joint_feasibility=True,
                                     rerank_top_k=rerank_top_k, rerank_max_chars=rerank_max_chars)
        stack.push_async_callback(engine.aclose)
        preview = engine.parser.preview
        metadata.update(encoder=client.model, reranker=ranker.model,
                        rerank_top_k=rerank_top_k, rerank_max_chars=rerank_max_chars,
                        rerank_cache=str(rerank_cache) if rerank_cache is not None else None,
                        parser=preview.model if end_to_end and preview.key and preview.model else None)
        snapshot = ood.Snapshot(engine.db)
        baseline = baseline or {}
        reuse_stats = Counter()
        rows = [
            await _case(
                engine, snapshot, case, end_to_end, encoder,
                baseline_case=baseline.get(case["case_id"]),
                recompute_rerank=recompute_rerank,
                reuse_stats=reuse_stats,
            )
            for case in cases
        ]
        if baseline:
            metadata["reuse"] = dict(reuse_stats)
        if isinstance(effective_ranker, _CachedReranker):
            metadata["rerank_cache_stats"] = dict(hits=effective_ranker.hits, misses=effective_ranker.misses)
        return rows


def evaluate(path, split="all", *, live=False, end_to_end=False, workers=3,
             rerank_top_k=10, rerank_max_chars=500, reuse_from: Path | None = None,
             recompute_rerank: bool = False, rerank_cache: Path | None = None):
    """预检整个冻结集。按题并行时每进程保留独立只读连接，同一题五路串行。"""
    splits = ("dev", "blind_test") if split == "all" else (split,)
    baseline = _load_baseline(reuse_from)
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
                        rerank_top_k=rerank_top_k, rerank_max_chars=rerank_max_chars,
                        reuse_from=str(reuse_from) if reuse_from else None,
                        recompute_rerank=bool(recompute_rerank),
                        rerank_cache=str(rerank_cache) if rerank_cache else None,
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
        results = asyncio.run(
            _live(
                path, cases, end_to_end, metadata,
                rerank_top_k=rerank_top_k, rerank_max_chars=rerank_max_chars,
                baseline=baseline, recompute_rerank=recompute_rerank, rerank_cache=rerank_cache,
            )
        )
    elif workers == 1:
        results = asyncio.run(
            _batch(
                path, cases, end_to_end, encoder,
                rerank_top_k=rerank_top_k, rerank_max_chars=rerank_max_chars,
                baseline=baseline, recompute_rerank=recompute_rerank, rerank_cache=rerank_cache,
            )
        )
    else:
        batches = [
            (path, cases[i::workers], end_to_end, encoder, rerank_top_k, rerank_max_chars,
             baseline, recompute_rerank, rerank_cache)
            for i in range(workers)
        ]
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
    parser.add_argument("--rerank-top-k", type=int, default=10, help="送入重排的头部候选数（默认 10）")
    parser.add_argument("--rerank-max-chars", type=int, default=500, help="单篇重排文本字符上限（0 表示不截断，默认 500）")
    parser.add_argument("--reuse-from", type=Path, default=None,
                        help="按 (case_id, hard_constraints) 复用既有基线 JSON，仅重跑条件变化题与新联合拒答拦截")
    parser.add_argument("--recompute-rerank", action="store_true",
                        help="配合 --reuse-from 复用 B0..B3，仅重算 B3+R 重排轨道")
    parser.add_argument("--rerank-cache", type=Path, default=None,
                        help="可选评测层重排 SQLite 缓存路径（默认关闭；测真实延迟时切勿开启）")
    parser.add_argument("--output", type=Path, default=os.getenv("KEYMIND_EVAL_OUTPUT") or None,
                        help="写入新 JSON 文件，含逐题计划、Top-10 和逐卡核验。也可设 KEYMIND_EVAL_OUTPUT")
    args = parser.parse_args(argv)
    if args.workers < 1:
        parser.error("--workers 必须为正数")
    if args.rerank_top_k < 1:
        parser.error("--rerank-top-k 必须为正数")
    if args.rerank_max_chars < 0:
        parser.error("--rerank-max-chars 必须为非负整数")
    if args.output and args.output.exists():
        parser.error("--output 已存在，请指定新文件")
    print("真实接口模式" if args.live else "离线替身 OfflineEncoder + OfflineReranker，不调用外部接口",
          "端到端解析" if args.end_to_end_parse else "标注硬条件", flush=True)
    try:
        report = evaluate(args.db, args.split, live=args.live, end_to_end=args.end_to_end_parse,
                          workers=args.workers, rerank_top_k=args.rerank_top_k,
                          rerank_max_chars=args.rerank_max_chars, reuse_from=args.reuse_from,
                          recompute_rerank=args.recompute_rerank, rerank_cache=args.rerank_cache)
        _report(report)
        if args.output:
            with args.output.open("x", encoding="utf8") as out:
                json.dump(report, out, ensure_ascii=False, indent=2, allow_nan=False)
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
