import asyncio
import math
import os
import re
from datetime import date

import httpx
from qdrant_client import QdrantClient, models
from rank_bm25 import BM25Okapi

from .store import release_root, revoked_sources


def tokens(text):
    # 英数型号整体保留，避免 ZXQ987 被拆成 98、87 等配列。
    result = []
    for part in re.findall(
        r"[a-z0-9]+(?:\.[a-z0-9]+)*%?|[\u4e00-\u9fff]+", text.lower()
    ):
        if part.isascii():
            result.append(part)
        else:
            result.extend(part)
            result.extend(part[i : i + 2] for i in range(len(part) - 1))
    return result


class Embeddings:
    """按返回的 index 对齐向量，不缓存访客问题。"""

    @classmethod
    def configured(cls):
        model = os.getenv("KEYMIND_EMBEDDING_MODEL", "").strip()
        url = os.getenv("KEYMIND_EMBEDDING_URL")
        if url:
            key = os.getenv("KEYMIND_EMBEDDING_API_KEY")
        elif model.startswith("text-embedding-v"):
            url = "https://dashscope.aliyuncs.com/compatible-mode/v1"
            key = os.getenv("DASHSCOPE_API_KEY")
        else:
            url = os.getenv("KEYMIND_MODEL_URL") or "https://api.openai.com/v1"
            key = os.getenv("KEYMIND_EMBEDDING_API_KEY") or os.getenv("KEYMIND_API_KEY")
        return cls(url, model, key) if model and key else None

    def __init__(self, url, model, key, transport=None):
        base = url.rstrip("/")
        self.url = base if base.endswith("/embeddings") else base + "/embeddings"
        self.model = model
        self.key = key
        self.transport = transport

    async def encode(self, texts):
        headers = {"Authorization": "Bearer " + self.key} if self.key else {}
        async with httpx.AsyncClient(transport=self.transport, timeout=2.0) as client:
            response = await client.post(
                self.url, json={"model": self.model, "input": texts}, headers=headers
            )
            response.raise_for_status()
            data = response.json()["data"]
        vectors = [None] * len(texts)
        dim = None
        for row in data:
            i = row["index"]
            vector = row["embedding"]
            if (
                type(i) != int
                or not 0 <= i < len(texts)
                or vectors[i] is not None
                or not isinstance(vector, list)
                or not vector
                or (dim and len(vector) != dim)
                or any(
                    type(v) not in (int, float) or not math.isfinite(v) for v in vector
                )
                or not any(vector)
            ):
                raise ValueError("向量结构无效")
            dim = len(vector)
            vectors[i] = vector
        if None in vectors:
            raise ValueError("向量缺失")
        return vectors


class Knowledge:
    def __init__(self, cards, embeddings=None):
        self.root = release_root()
        self.cards = cards
        self.docs = [
            c["title"] + " " + " ".join(c["keywords"]) + " " + c["summary"]
            for c in cards
        ]
        self.bm = BM25Okapi([tokens(d) for d in self.docs]) if cards else None
        self.embeddings = embeddings
        self.index = None
        self.lock = asyncio.Lock()

    def valid(self, c):
        try:
            return self._valid(c, revoked_sources(self.root))
        except (OSError, ValueError):
            return False

    def _eligible(self, category):
        # 每轮召回只读一次撤销清单。向量调用返回后以及发出引用前重新核验。
        revoked = revoked_sources(self.root)
        return tuple(
            i
            for i, card in enumerate(self.cards)
            if card["category"] == category and self._valid(card, revoked)
        )

    def _valid(self, c, revoked):
        return (
            (
                c["status"] == "published"
                or (self.root is None and c["status"] == "sample")
            )
            and c["revoked"] is False
            and c.get("expires", "9999-12-31") >= date.today().isoformat()
            and c["sourceId"] not in revoked
        )

    async def _similarity(self, question, eligible):
        async with self.lock:
            if not self.index or self.index[0] != eligible:
                vectors = await self.embeddings.encode([self.docs[i] for i in eligible])
                db = QdrantClient(":memory:")
                dim = len(vectors[0])
                db.create_collection(
                    "cards",
                    vectors_config=models.VectorParams(
                        size=dim, distance=models.Distance.COSINE
                    ),
                )
                db.upsert(
                    "cards",
                    [
                        models.PointStruct(id=i, vector=v)
                        for i, v in zip(eligible, vectors, strict=True)
                    ],
                )
                self.index = (eligible, db, dim)
            _, db, dim = self.index
        (vector,) = await self.embeddings.encode([question])
        if len(vector) != dim:
            raise ValueError("查询向量维度不一致")
        hits = db.query_points("cards", query=vector, limit=len(eligible)).points
        return {hit.id: hit.score for hit in hits if math.isfinite(hit.score)}

    async def retrieve(self, question, category):
        eligible = self._eligible(category)
        if not eligible:
            return []
        scores = {}
        if self.embeddings:
            try:
                async with asyncio.timeout(4):
                    scores = await self._similarity(question, eligible)
            except Exception:
                # 向量服务为可选通道。CancelledError 继续向上传播。
                scores = {}
        return self.search(question, category, scores)

    def search(self, question, category, similarity=None):
        if self.bm is None:
            return []
        words = tokens(question)
        scores = self.bm.get_scores(words)
        results = []
        for i in self._eligible(category):
            c = self.cards[i]
            match = max(
                (
                    len(k)
                    for k in c["keywords"]
                    if k.lower() in (words if k.isascii() else question.lower())
                ),
                default=0,
            )
            semantic = max(0.0, (similarity or {}).get(i, 0.0))
            if not match and scores[i] < 9 and semantic < 0.8:
                continue
            results.append((scores[i] + match * 8 + semantic * 5, c))
        unique = {}
        for _, c in sorted(results, key=lambda r: -r[0]):
            unique.setdefault((c["sourceId"], c["passageId"]), c)
        return list(unique.values())[:3]
