"""离线与显式真实接口知识检索评测工具。默认仅使用词法替身，不发起外网请求。"""

import argparse
import asyncio
import csv
import math
import os
import time
from collections import Counter
from pathlib import Path

from rank_bm25 import BM25Okapi

from backend.infrastructure.config import load_config
from backend.infrastructure.knowledge import Knowledge
from backend.infrastructure.retrieval import Embeddings, Reranker, tokens
from backend.infrastructure.store import ROOT
from backend.knowledge_build import build


class OfflineVectors:
    def __init__(self, docs):
        self.vocab = sorted({w for d in docs for w in tokens(d) if len(w) > 1})
        self.positions = {word: i for i, word in enumerate(self.vocab)}

    async def encode(self, texts):
        result = []
        for text in texts:
            # 保持原词表顺序和末尾常量，避免每篇文档逐个查找全部缺失词。
            vector = [0.0] * (len(self.vocab) + 1)
            for word, count in Counter(tokens(text)).items():
                if (index := self.positions.get(word)) is not None:
                    vector[index] = float(count)
            vector[-1] = 0.01
            result.append(vector)
        return result


class OfflineRank:
    async def rank(self, query, documents, top_n):
        terms = set(tokens(query))
        def overlap(i):
            return sum(len(w) for w in terms.intersection(tokens(documents[i])))
        return sorted(range(len(documents)), key=overlap, reverse=True)[:top_n]


class Measured(Knowledge):
    vector_calls = 0

    async def _similarity(self, question, eligible):
        scores = await super()._similarity(question, eligible)
        self.vector_calls += 1
        return scores


class Legacy(Measured):
    def __init__(self, cards, vectors):
        super().__init__(cards, vectors)
        self.docs = [" ".join([c["title"], *c["keywords"], c["summary"]]) for c in cards]
        self.bm = BM25Okapi([tokens(d) for d in self.docs])

    def _rank(self, question, eligible, similarity, preferred):
        words = tokens(question)
        scores = self.bm.get_scores(words)
        result = {}
        for i in eligible:
            match = max((len(k) for k in self.cards[i]["keywords"]
                         if k.lower() in (words if k.isascii() else question.lower())), default=0)
            semantic = max(0, similarity.get(i, 0))
            if match or scores[i] >= 9 or semantic >= 0.8:
                result[i] = scores[i] + match * 8 + semantic * 5
        return sorted(result, key=result.get, reverse=True)


def percentile(values, p):
    ordered = sorted(values)
    return ordered[math.ceil(p * len(ordered)) - 1]


def load_cases(cards, eval_path=None):
    path = Path(eval_path) if eval_path else ROOT / "knowledge/eval.tsv"
    with path.open(encoding="utf8") as f:
        cases = list(csv.DictReader(f, delimiter="\t"))
    if not cases:
        raise ValueError("评测题集为空")
    ids = {c["passageId"] for c in cards}
    if len(ids) != len(cards) or any(r["passageId"] not in ids | {"-"} for r in cases):
        raise ValueError("评测目标缺失或有歧义")
    targets = {r["passageId"] for r in cases}
    if eval_path is None and (ids - targets or "-" not in targets):
        raise ValueError(f"评测必须含拒答和全部正式段落，缺少 {sorted(ids - targets)}")
    return cases


async def run_suite(label, kb, cases, *, strict_vectors=True):
    top = {1: 0, 2: 0, 3: 0}
    rejected = negatives = degraded = 0
    latencies = []
    legacy = isinstance(kb, Legacy)
    for row in cases:
        q, page, target = row["question"], row["page"], row["passageId"]
        calls = kb.vector_calls
        start = time.perf_counter()
        found = await kb.retrieve(q, page, cross_category=not legacy)
        latencies.append((time.perf_counter() - start) * 1000)
        if kb.vector_calls != calls + 1:
            degraded += 1
            if strict_vectors:
                raise RuntimeError("向量通道降级，无法评测")
        result = [c["passageId"] for c in found]
        if target == "-":
            negatives += 1
            rejected += not result
        else:
            for k in (1, 2, 3):
                if target in result[:k]:
                    top[k] += 1
        if (bool(result) if target == "-" else target not in result):
            print(label, q, result)
    positives = len(cases) - negatives
    pos_text = (
        f"Top-1 {top[1]}/{positives} ({top[1]/positives:.1%}) "
        f"Top-2 {top[2]}/{positives} ({top[2]/positives:.1%}) "
        f"Top-3 {top[3]}/{positives} ({top[3]/positives:.1%})"
        if positives
        else "Top-3 0/0"
    )
    neg_text = (
        f"拒答 {rejected}/{negatives} ({rejected/negatives:.1%})"
        if negatives
        else "拒答 0/0"
    )
    timing = (
        f"P50/P90/P95/P99 {percentile(latencies, 0.5):.1f}/"
        f"{percentile(latencies, 0.9):.1f}/{percentile(latencies, 0.95):.1f}/"
        f"{percentile(latencies, 0.99):.1f} ms"
    )
    extra = f" 降级 {degraded}" if not strict_vectors else ""
    print(f"{label} {pos_text} {neg_text} · {timing}{extra}")
    return degraded


async def evaluate(
    *,
    live=False,
    rerank=False,
    rerank_model=None,
    eval_path=None,
    use_cache=True,
):
    cards = build()
    cases = load_cases(cards, eval_path)
    category = {c["passageId"]: c["category"] for c in cards}
    cross = sum(
        r["page"] != category[r["passageId"]] for r in cases if r["passageId"] != "-"
    )
    if not live:
        print(f"{len(cases)} 题，跨品类正例 {cross}，词法替身 OfflineVectors / OfflineRank")
        vectors = OfflineVectors(Knowledge(cards).docs)
        for label, kb in [
            ("旧线性", Legacy(cards, vectors)),
            ("RRF", Measured(cards, vectors)),
            ("RRF+重排", Measured(cards, vectors, OfflineRank())),
        ]:
            await run_suite(label, kb, cases, strict_vectors=True)
        return 0

    load_config()
    emb = Embeddings.configured()
    if not emb:
        print("缺少向量模型配置（KEYMIND_EMBEDDING_MODEL 与对应密钥），无法执行真实评测。")
        return 1
    cache_dir = str(ROOT / ".local/vectors") if use_cache else None
    print(
        f"{len(cases)} 题，跨品类正例 {cross}，真实向量 {emb.model}，"
        f"缓存 {'开启' if use_cache else '关闭'}"
    )
    vectors = OfflineVectors(Knowledge(cards).docs)
    await run_suite("旧线性(离线)", Legacy(cards, vectors), cases, strict_vectors=True)
    await run_suite("RRF(离线替身)", Measured(cards, vectors), cases, strict_vectors=True)

    real_kb = Measured(cards, emb, cache_dir=cache_dir)
    failed = 0
    try:
        t0 = time.perf_counter()
        await real_kb._vectors(real_kb._eligible(None))
        print(f"词卡向量预热/加载 {(time.perf_counter() - t0) * 1000:.1f} ms")
        degraded = await run_suite("RRF(真实向量)", real_kb, cases, strict_vectors=False)
        if degraded == len(cases):
            failed = 1

        if rerank or rerank_model:
            ranker = (
                Reranker(
                    os.getenv("KEYMIND_RERANK_URL") or Reranker.DASH,
                    rerank_model,
                    os.getenv("KEYMIND_RERANK_API_KEY") or os.getenv("DASHSCOPE_API_KEY"),
                )
                if rerank_model
                else Reranker.configured()
            )
            if not ranker:
                print("缺少重排模型配置（KEYMIND_RERANK_MODEL 或 --rerank-model），跳过重排。")
                return 1
            rerank_kb = Measured(cards, emb, ranker, cache_dir=cache_dir)
            try:
                degraded_r = await run_suite(
                    f"RRF+真实重排({ranker.model})",
                    rerank_kb,
                    cases,
                    strict_vectors=False,
                )
                if degraded_r == len(cases):
                    failed = 1
            finally:
                await ranker.aclose()
    finally:
        await emb.aclose()
    return failed


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="调用已配置的真实向量/重排接口")
    parser.add_argument("--rerank", action="store_true", help="在 --live 下追加真实重排对比")
    parser.add_argument("--rerank-model", help="显式指定重排模型名（需配合 --live）")
    parser.add_argument("--eval-file", type=Path, help="指定独立留出评测 TSV 路径")
    parser.add_argument("--no-cache", action="store_true", help="关闭本地向量缓存以测冷启动")
    args = parser.parse_args(argv)
    return asyncio.run(
        evaluate(
            live=args.live,
            rerank=args.rerank,
            rerank_model=args.rerank_model,
            eval_path=args.eval_file,
            use_cache=not args.no_cache,
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
