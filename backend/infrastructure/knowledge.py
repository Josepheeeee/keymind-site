import asyncio
import hashlib
import json
import math
import re
import tempfile
from datetime import date
from pathlib import Path

from qdrant_client import QdrantClient, models
from rank_bm25 import BM25Okapi

from .retrieval import Embeddings as Embeddings, rrf_fuse, tokens, validate_vectors
from .store import release_root, revoked_sources
from .warmup import quiet_warmup_logs


def cached_vectors(path, count):
    try:
        return validate_vectors(json.loads(path.read_bytes()), count)
    except (OSError, ValueError, TypeError, OverflowError):
        return None


def save_vectors(path, vectors):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_text(json.dumps(vectors), encoding="utf8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


class Knowledge:
    def __init__(self, cards, embeddings=None, reranker=None, cache_dir=None):
        self.root = release_root()
        self.cards = cards
        self.docs = [
            " ".join([c["title"], *c["keywords"], c["summary"], c.get("body") or ""])
            for c in cards
        ]
        corpus = [tokens(d) for d in self.docs]
        self.terms = [set(words) for words in corpus]
        self.bm = BM25Okapi(corpus) if cards else None
        self.embeddings = embeddings
        self.reranker = reranker
        self.cache_dir = cache_dir
        self.index = None
        self.lock = asyncio.Lock()

    def valid(self, c):
        try:
            return self._valid(c, revoked_sources(self.root))
        except (OSError, ValueError):
            return False

    def _eligible(self, category):
        revoked = revoked_sources(self.root)
        return tuple(
            i for i, card in enumerate(self.cards)
            if (category is None or card["category"] == category)
            and self._valid(card, revoked)
        )

    def _valid(self, c, revoked):
        try:
            expires = date.fromisoformat(c.get("expires", "9999-12-31"))
        except (TypeError, ValueError):
            return False
        return (
            (c["status"] == "published" or (self.root is None and c["status"] == "sample"))
            and c["revoked"] is False and expires >= date.today()
            and c["sourceId"] not in revoked
            and revoked.isdisjoint(c.get("supportingSourceIds", []))
        )

    async def _vectors(self, eligible):
        docs = [self.docs[i] for i in eligible]
        if not self.cache_dir:
            return await self.embeddings.encode(docs)
        identity = [self.embeddings.url, self.embeddings.model, docs]
        digest = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        path = Path(self.cache_dir) / (digest + ".json")
        vectors = await asyncio.to_thread(cached_vectors, path, len(docs))
        if vectors is None:
            vectors = await self.embeddings.encode(docs)
            try:
                await asyncio.to_thread(save_vectors, path, vectors)
            except OSError:
                pass
        return vectors

    async def warmup(self):
        if not self.embeddings:
            return
        # 语音词卡和 RAGAgent 都先跨品类召回。只编码有效词卡，不构造访客问题。
        eligible = await asyncio.to_thread(self._eligible, None)
        if eligible:
            with quiet_warmup_logs():
                await self._ensure_index(eligible)
                # 缓存命中时不会调用 encode，也提前准备好首问所需的连接池。
                if prepare := getattr(self.embeddings, "prepare", None):
                    await prepare()

    async def aclose(self):
        for service in (self.embeddings, self.reranker):
            if close := getattr(service, "aclose", None):
                await close()
        if self.index:
            self.index[1].close()
            self.index = None

    @staticmethod
    def _build_index(eligible, vectors):
        db = QdrantClient(":memory:")
        dim = len(vectors[0])
        db.create_collection(
            "cards", vectors_config=models.VectorParams(
                size=dim, distance=models.Distance.COSINE
            ),
        )
        db.upsert("cards", [
            models.PointStruct(id=i, vector=v)
            for i, v in zip(eligible, vectors, strict=True)
        ])
        return eligible, db, dim

    async def _ensure_index(self, eligible):
        async with self.lock:
            if not self.index or self.index[0] != eligible:
                vectors = await self._vectors(eligible)
                self.index = await asyncio.to_thread(self._build_index, eligible, vectors)
            return self.index

    async def _similarity(self, question, eligible):
        _, db, dim = await self._ensure_index(eligible)
        (vector,) = await self.embeddings.encode([question])
        if len(vector) != dim:
            raise ValueError("查询向量维度不一致")
        hits = db.query_points("cards", query=vector, limit=len(eligible)).points
        return {hit.id: hit.score for hit in hits if math.isfinite(hit.score)}

    def _rank(self, question, eligible, similarity, preferred):
        words = tokens(question)
        if not words or not eligible:
            return []
        # 陌生英数型号不能靠相似度或伴随的通用术语获得出处。
        codes = {w for w in words if re.search("[a-z]", w) and re.search("[0-9]", w)}
        eligible = [i for i in eligible if codes <= self.terms[i]]
        scores = self.bm.get_scores(words)
        lexical, aliases, semantic = {}, {}, {}
        # 先删除整段通用问法，避免“是什么”等词与相邻字符跨界生成伪证据。
        topic = re.sub(
            r"是什么意思|是什么|为什么|能不能|可不可以|不能|可以|怎么|如何|什么|"
            r"区别|键盘|键帽|轴体|哪个|多少|这个|一定", " ", question
        )
        specific = {w for w in tokens(topic) if len(w) >= 2}

        def matches(keyword):
            if keyword.isascii():
                return bool(re.search(r"(?<![a-z0-9])" + re.escape(keyword)
                                      + r"(?![a-z0-9])", question, re.I))
            return keyword.lower() in question.lower()
        for i in eligible:
            match = max((len(k) for k in self.cards[i]["keywords"] if matches(k)), default=0)
            overlap = specific & self.terms[i]
            if match:
                aliases[i] = match
            short_match = overlap and (
                len(specific) == 1 or (len(specific) <= 3 and scores[i] >= 5)
            )
            if match or short_match or len(overlap) >= 2:
                lexical[i] = scores[i]
            if 0.62 <= similarity.get(i, 0) <= 1.00001:
                semantic[i] = similarity[i]
        def ordered(channel):
            return sorted(channel, key=channel.get, reverse=True)

        rankings = [ordered(lexical), ordered(aliases), ordered(semantic)]
        weights = [1, 1.2, 1]
        if preferred:
            # 仅在已有依据的候选间给予页面品类小幅加分。
            local = [i for i in rrf_fuse(rankings, weights)
                     if self.cards[i]["category"] == preferred]
            rankings.append(local)
            weights.append(0.05)
        return rrf_fuse(rankings, weights)

    def _unique(self, order, category):
        allowed = set(self._eligible(category))
        unique = {}
        for i in order:
            if i in allowed:
                c = self.cards[i]
                unique.setdefault((c["sourceId"], c["passageId"]), i)
        return list(unique.values())

    async def retrieve(self, question, category, *, cross_category=False, top_k=3):
        scope = None if cross_category else category
        eligible = self._eligible(scope)
        if not eligible:
            return []
        scores = {}
        if self.embeddings:
            try:
                async with asyncio.timeout(4):
                    scores = await self._similarity(question, eligible)
            except Exception:
                scores = {}
        order = self._rank(question, eligible, scores, category if cross_category else None)
        pool = self._unique(order, scope)[:10]
        if self.reranker and len(pool) > 1:
            top = await self.reranker.rank(question, [self.docs[i] for i in pool], top_k)
            pool = [pool[i] for i in top] + pool
        return [self.cards[i] for i in self._unique(pool, scope)[:top_k]]

    def search(self, question, category, similarity=None):
        order = self._rank(question, self._eligible(category), similarity or {}, None)
        return [self.cards[i] for i in self._unique(order, category)[:3]]
