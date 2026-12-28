import asyncio
import math
import os
import re
from collections import defaultdict

import httpx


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


class _ClientPool:
    """在同一事件循环与 transport 下复用 AsyncClient，减少重复 TLS 握手。"""

    def __init__(self, timeout):
        self.timeout = timeout
        self._client = None
        self._key = None
        self._lock = asyncio.Lock()

    def _create(self, transport):
        return httpx.AsyncClient(transport=transport, timeout=self.timeout)

    def _ready(self, loop, transport):
        return self._client is not None and not self._client.is_closed and self._key == (loop, transport)

    def _install(self, client, loop, transport):
        if self._client and not self._client.is_closed and self._key and self._key[0] is loop:
            loop.create_task(self._client.aclose())
        self._client, self._key = client, (loop, transport)

    async def prepare(self, transport):
        # 初次加载系统证书不占用事件循环。并发编码只创建一个池。
        async with self._lock:
            loop = asyncio.get_running_loop()
            if not self._ready(loop, transport):
                client = await asyncio.to_thread(self._create, transport)
                self._install(client, loop, transport)

    def get(self, transport, *, loop=None):
        # 工作线程只取已准备好的客户端，创建和替换均由所属循环协调。
        if loop is not None:
            if not self._ready(loop, transport):
                raise RuntimeError("客户端已失效")
        else:
            loop = asyncio.get_running_loop()
            if not self._ready(loop, transport):
                self._install(self._create(transport), loop, transport)
        return self._client

    async def aclose(self):
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
        self._client = None
        self._key = None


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
        self._pool = _ClientPool(timeout=8.0)

    async def _encode_batch(self, texts):
        headers = {"Authorization": "Bearer " + self.key} if self.key else {}
        client = self._pool.get(self.transport)
        for delay in (0, .25, .5):
            if delay:
                await asyncio.sleep(delay)
            response = await client.post(
                self.url, json={"model": self.model, "input": texts}, headers=headers
            )
            if response.status_code != 429:
                break
        if not response.is_success:
            # HTTPStatusError 默认携带原始请求和响应，仅保留状态码与操作名。
            request = httpx.Request("POST", "/embeddings")
            raise httpx.HTTPStatusError(f"向量请求失败 HTTP {response.status_code}", request=request,
                                        response=httpx.Response(response.status_code, request=request))
        data = response.json()["data"]
        vectors = [None] * len(texts)
        for row in data:
            i = row["index"]
            if type(i) != int or not 0 <= i < len(texts) or vectors[i] is not None:
                raise ValueError("向量编号无效")
            vectors[i] = row["embedding"]
        return validate_vectors(vectors, len(texts))

    async def prepare(self):
        await self._pool.prepare(self.transport)

    async def encode(self, texts):
        await self.prepare()
        if self.model.startswith("text-embedding-v") and len(texts) > 10:
            sem = asyncio.Semaphore(4)

            async def run_batch(chunk):
                async with sem:
                    return await self._encode_batch(chunk)

            # 任何一批失败或预热被取消，都先收回其余请求，再允许关闭连接池。
            async with asyncio.TaskGroup() as group:
                batches = [
                    group.create_task(run_batch(texts[i : i + 10]))
                    for i in range(0, len(texts), 10)
                ]
            vectors = [vector for batch in batches for vector in batch.result()]
            return validate_vectors(vectors, len(texts))
        return await self._encode_batch(texts)

    async def aclose(self):
        await self._pool.aclose()


def validate_vectors(vectors, count):
    if not isinstance(vectors, list) or len(vectors) != count:
        raise ValueError("向量缺失")
    for vector in vectors:
        if (not isinstance(vector, list) or not any(vector)
                or len(vector) != len(vectors[0])
                or any(type(v) not in (int, float) or not math.isfinite(v) for v in vector)):
            raise ValueError("向量结构无效")
    return vectors


def rrf_fuse(rankings, weights=None, k=60):
    """每路按首次出现的顺序计名次，同分保留首次出现顺序。"""
    scores = defaultdict(float)
    if weights is None:
        weights = [1] * len(rankings)
    for ranking, weight in zip(rankings, weights, strict=True):
        for rank, item in enumerate(dict.fromkeys(ranking), 1):
            scores[item] += weight / (k + rank)
    return sorted(scores, key=scores.get, reverse=True)


class Reranker:
    DASH = "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank"

    @classmethod
    def configured(cls):
        model = os.getenv("KEYMIND_RERANK_MODEL", "").strip()
        url = os.getenv("KEYMIND_RERANK_URL", "").strip()
        key = os.getenv("KEYMIND_RERANK_API_KEY")
        if not url:
            key = key or os.getenv("DASHSCOPE_API_KEY")
        return cls(url or cls.DASH, model, key) if model and (url or key) else None

    def __init__(self, url, model, key=None, transport=None, *, timeout=1.5):
        url = url.rstrip("/")
        self.dash = url.endswith("/text-rerank")
        self.url = url if self.dash or url.endswith("/rerank") else url + "/rerank"
        self.model, self.key, self.transport = model, key, transport
        self.timeout = timeout
        self._pool = _ClientPool(timeout=1)

    async def client(self):
        await self._pool.prepare(self.transport)
        return await asyncio.to_thread(self._pool.get, self.transport, loop=asyncio.get_running_loop())

    async def rank(self, query, documents, top_n):
        limit = min(top_n, len(documents))
        original = list(range(limit))
        if limit < 1:
            return []
        inputs = dict(query=query, documents=documents)
        payload = (dict(model=self.model, input=inputs, parameters=dict(top_n=limit))
                   if self.dash else dict(model=self.model, **inputs, top_n=limit))
        headers = {"Authorization": "Bearer " + self.key} if self.key else {}
        try:
            async with asyncio.timeout(self.timeout):
                client = await self.client()
                response = await client.post(self.url, json=payload, headers=headers)
                response.raise_for_status()
                data = response.json()
                order = [r["index"] for r in data.get("output", data)["results"]]
                if (len(order) == len(set(order)) == limit
                        and all(type(i) is int and 0 <= i < len(documents) for i in order)):
                    return order
        except Exception:
            pass  # 可选服务，禁止记录请求、响应及凭据。
        return original

    async def aclose(self):
        await self._pool.aclose()
