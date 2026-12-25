"""离线对照，向量和重排均为确定性词法替身，不读取答案生成信号。"""

import asyncio
import csv
from collections import Counter

from rank_bm25 import BM25Okapi

from backend.infrastructure.knowledge import Knowledge
from backend.infrastructure.retrieval import tokens
from backend.infrastructure.store import ROOT
from backend.knowledge_build import build


class OfflineVectors:
    def __init__(self, docs):
        self.vocab = sorted({w for d in docs for w in tokens(d) if len(w) > 1})

    async def encode(self, texts):
        result = []
        for text in texts:
            words = Counter(tokens(text))
            result.append([float(words[w]) for w in self.vocab] + [0.01])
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


async def evaluate():
    cards = build()
    with (ROOT / "knowledge/eval.tsv").open(encoding="utf8") as f:
        cases = list(csv.DictReader(f, delimiter="\t"))
    ids = {c["passageId"] for c in cards}
    if len(ids) != len(cards) or any(r["passageId"] not in ids | {"-"} for r in cases):
        raise ValueError("评测目标缺失或有歧义")
    targets = {r["passageId"] for r in cases}
    if ids - targets or "-" not in targets:
        raise ValueError(f"评测必须含拒答和全部正式段落，缺少 {sorted(ids - targets)}")
    category = {c["passageId"]: c["category"] for c in cards}
    cross = sum(r["page"] != category[r["passageId"]] for r in cases if r["passageId"] != "-")
    print(f"{len(cases)} 题，跨品类正例 {cross}，词法替身 OfflineVectors / OfflineRank")
    vectors = OfflineVectors(Knowledge(cards).docs)
    for label, kb in [
        ("旧线性", Legacy(cards, vectors)),
        ("RRF", Measured(cards, vectors)),
        ("RRF+重排", Measured(cards, vectors, OfflineRank())),
    ]:
        hits = rejected = negatives = 0
        for row in cases:
            q, page, target = row["question"], row["page"], row["passageId"]
            calls = kb.vector_calls
            found = await kb.retrieve(q, page, cross_category=not isinstance(kb, Legacy))
            if kb.vector_calls != calls + 1:
                raise RuntimeError("向量通道降级，无法评测")
            result = [c["passageId"] for c in found]
            if target == "-":
                negatives += 1
                rejected += not result
            else:
                hits += target in result
            if (bool(result) if target == "-" else target not in result):
                print(label, q, result)
        positives = len(cases) - negatives
        print(f"{label} Top-3 {hits}/{positives} ({hits/positives:.1%}) "
              f"拒答 {rejected}/{negatives} ({rejected/negatives:.1%})")


if __name__ == "__main__":
    asyncio.run(evaluate())
