"""实验台账双轨召回。只读快照，按版本先核对硬条件，再对完整合格池排序。"""

import asyncio
import json
import re
import sqlite3
import time
from collections import OrderedDict, defaultdict
from contextlib import closing
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
from typing import Protocol

import numpy as np
from rank_bm25 import BM25Okapi

from backend.infrastructure.retrieval import Embeddings, Reranker, rrf_fuse, tokens, validate_vectors

from .normalize import compact
from .query import AttributeSchemaRetriever, QueryParser, QueryPlan

__all__ = [
    "AttributeSchemaRetriever",
    "QueryParser",
    "QueryPlan",
    "ProductRecallEngine",
    "RecallResponse",
    "build_compact_rerank_doc",
    "compact_rerank_doc",
]

_LOCAL = Path(__file__).resolve().parents[2] / ".local/experimental_v3"
_MODES = ("rule", "bm25", "vector", "hybrid", "hybrid_rerank")
_CHOICES = (list, tuple, set, frozenset)


class Encoder(Protocol):
    async def encode(self, texts: list[str]) -> list[list[float]]: ...


class Ranker(Protocol):
    async def rank(self, query: str, documents: list[str], top_n: int) -> list[int]: ...


@dataclass
class RecallResponse:
    """mode 保留请求路线。确认、未知放行、排除三项互斥，合计为 checked。"""

    query_plan: QueryPlan
    mode: str
    checked: int
    hard_matched_total: int
    unknown_passed_total: int
    rejected_total: int
    degraded: bool
    degrade_reason: str | None
    latency_ms: float
    results: list[dict]


@dataclass(frozen=True)
class _DocEntry:
    structured: str
    longtail: str
    full: str
    digest: str
    tokens: tuple[str, ...]


@dataclass
class _Candidate:
    card: dict
    missing: list[str]
    attributes: list[dict]
    doc: str = ""
    structured: str = ""
    longtail: str = ""
    digest: str = ""
    doc_tokens: tuple[str, ...] = ()
    scores: dict = field(default_factory=lambda: dict.fromkeys(("bm25", "vector", "rrf", "rerank", "final")))


_CANONICAL_SUFFIX = re.compile(r"\s*\([a-z0-9_]+\)\s*:")
_FACET_HEADER = re.compile(r"^\[([a-zA-Z0-9_]+)\]$")
_HIGHLIGHTS = {"sound_impression": "听感", "pros": "优点", "cons": "缺点"}


def build_compact_rerank_doc(structured: str, longtail: str, query_text: str = "", *,
                             max_chars: int = 350) -> str:
    """只压缩发给重排器的副本，原文仍供 BM25、向量检索和证据回查。"""
    return compact_rerank_doc(structured, longtail, query_text, max_chars=max(1, min(350, max_chars)))


def compact_rerank_doc(structured: str, longtail: str, query_text: str = "", *, max_chars: int = 500) -> str:
    """构造品类无关的紧凑重排文本：保留身份头、核心规范参数与按查询相关的去重评价片段。"""
    if max_chars <= 0:
        return "\n".join(part for part in (structured, longtail) if part).strip()

    s_lines = [line.strip() for line in (structured or "").splitlines() if line.strip()]
    header = s_lines[0] if s_lines else ""
    if len(header) > 80:
        header = header[:52] + "…" + header[-27:]  # 版本名在型号别名之后
    core_items = []
    for line in s_lines[1:]:
        label, _, value = _CANONICAL_SUFFIX.sub(":", line, count=1).partition(":")
        value = value.strip()
        if value and value.casefold() not in {"unknown", "null", "未知"}:
            core_items.append(f"{label}:{value}")

    # 从长尾与口碑中提取去重片段，跳过噪声区块；按查询词命中优先，其次保留口碑评价。
    snippets = []
    seen: set[str] = set()
    facet = None
    query_terms = set(tokens(query_text)) if query_text else set()
    for raw in (longtail or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if match := _FACET_HEADER.match(line):
            facet = match.group(1)
            continue
        if facet == "competitor_or_noise":
            continue
        norm = " ".join(line.split())
        if norm in seen:
            continue
        seen.add(norm)
        hits = len(query_terms.intersection(tokens(norm))) if query_terms else 0
        snippets.append((hits, facet, norm))

    # 每类优先取最贴近问题的一条，预留独立空间，避免单条长评挤掉缺点。
    snippets.sort(key=lambda row: (row[0], bool(row[1])), reverse=True)
    best = {}
    for _, facet, text in snippets:
        best.setdefault(facet, text)
    highlights = [f"{label}:{best[key][:22]}" for key, label in _HIGHLIGHTS.items() if key in best]
    remaining = max_chars - len(header) - sum(len(line) + 1 for line in highlights)
    core = []
    for item in core_items:
        if len(item) + 1 <= remaining:
            core.append(item)
            remaining -= len(item) + 1
    parts = [header, "；".join(core), *highlights]
    for _, facet, text in snippets:
        if remaining < 12:
            break
        if facet in _HIGHLIGHTS and text == best[facet]:
            continue
        parts.append(text[:remaining - 1])
        remaining -= len(parts[-1]) + 1
    return "\n".join(filter(None, parts))[:max_chars]


def _constraints(raw):
    """合并多个预算写法的交集，所有金额在比较前必须已经是整数分。"""
    constraints = dict(raw)
    price = constraints.pop("price_fen", {})
    bounds = dict(price) if isinstance(price, dict) else {"min": price, "max": price}
    for name, combine in (("min", max), ("max", min)):
        value = constraints.pop(f"price_{name}_fen", None)
        if value is not None:
            bounds[name] = combine(value, bounds[name]) if bounds.get(name) is not None else value
    if bounds:
        if set(bounds) - {"min", "max"} or any(
                v is not None and (type(v) is not int or v < 0) for v in bounds.values()):
            raise ValueError("预算必须使用非负整数分")
        constraints["price_fen"] = bounds
    return constraints


def _impossible(wanted):
    if isinstance(wanted, dict):
        low, high = wanted.get("min"), wanted.get("max")
        return low is not None and high is not None and low > high
    return isinstance(wanted, _CHOICES) and not wanted


def _overlap(low, high, wanted):
    """同一行证据与条件相交。起售价只能证明下界，未知上界不可当作低于预算下限。"""
    if isinstance(wanted, dict):
        lower, upper = wanted.get("min"), wanted.get("max")
    else:
        lower = upper = wanted
    if upper is not None and low is not None and low > upper:
        return False
    if lower is not None and high is not None and high < lower:
        return False
    if low is None or (lower is not None and high is None and low < lower):
        return None
    return True


def _matches(row, wanted):
    if isinstance(wanted, _CHOICES):
        outcomes = {_matches(row, choice) for choice in wanted}
        return True if True in outcomes else None if None in outcomes else False
    value = row["value_norm_str"]
    if value is None:
        return _overlap(row["value_norm_num"], row["value_norm_num_max"], wanted)
    if row["canonical_key"] == "connectivity" and wanted == "wireless":
        return value in ("wireless", "dual_mode", "tri_mode")
    return value == (str(wanted).lower() if isinstance(wanted, bool) else wanted)


def _check_field(version, key, wanted, rows):
    """单个版本的单个条件，返回明确命中、明确冲突或未知，以及命中的原始证据。"""
    summary = None
    if key == "price_fen":
        # 先用整数分否决越界，再逐条检查，不能用多条离散报价填补中间空档。
        summary = _overlap(version["price_min_fen"], version["price_max_fen"], wanted)
        if summary is False:
            return False, []
    if not rows:
        return summary, []
    effective = [r for r in rows if not r["inherited_from_model"]] or rows
    outcomes = [(_matches(r, wanted), r) for r in effective]
    hits = [r for ok, r in outcomes if ok]
    if hits:
        return True, hits
    # 起售价等开放区间不足以判断是否满足下限，不能作为确定的反例。
    return (None if any(ok is None for ok, _ in outcomes) else False), []


def _candidate(version, missing, matched):
    card = dict(version)
    del card["data_tier"], card["unknown_core_fields_json"]
    card["match_tier"] = "lenient_unknown" if missing else "confirmed"
    warnings = [f"{key} 未知" for key in missing]
    if card["price_basis"] != "official_verified":
        note = "视频口述参考价，未经官网核价" if card["price_basis"] == "video_estimate" else "价格未知"
        warnings.append(f"price_basis={card['price_basis']}（{note}）")
    card["unknown_warnings"] = warnings
    return _Candidate(card, missing, matched)


def _check_colors(version, colors, rows):
    """色系字段接受简称，例如「黑色」可命中「曜石黑」。"""
    def matches(row):
        text = compact(row["value_norm_str"] or row["value_raw"])
        return any(color.removesuffix("色") in text for color in colors)

    effective = [r for r in rows if not r["inherited_from_model"]] or rows
    hits = [r for r in effective if matches(r)]
    # 版本名只查原词，且去掉已知轴名，避免把「静音红轴」当成红色外壳。
    label = compact(version["variant_label"])
    if switch := version["switch_name_norm"]:
        label = label.replace(compact(switch), "")
    if hits or any(color in label for color in colors):
        return True, hits
    return (False if effective else None), []


def _filter(db, plan, lenient, joint_feasibility=False):
    constraints = _constraints(plan.hard_constraints)
    color_filter = plan.category == "keyboard" and isinstance(constraints.get("color_family"), list)
    if color_filter:
        colors = [compact(c) for c in constraints["color_family"]]
        constraints["color_family"] = [c for c in colors if c.removesuffix("色")]
    if any(_impossible(value) for value in constraints.values()):
        # 条件本身无解，连证据未知的版本也不可能满足。
        total, = db.execute("SELECT count(*) FROM product_versions WHERE category=?", (plan.category,)).fetchone()
        return total, {}
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    evidence = defaultdict(list)
    if constraints:
        for row in cursor.execute("""
            SELECT version_id,canonical_key,value_raw,value_norm_num,value_norm_num_max,value_norm_str,
                   unit,inherited_from_model,source_bvid,source_ts,source_quote AS quote
            FROM version_attributes JOIN product_versions USING(version_id)
            WHERE category=? AND attr_tier='core_normalized'
              AND canonical_key IN (SELECT value FROM json_each(?))
            ORDER BY attr_id""", (plan.category, json.dumps(list(constraints)))):
            evidence[row["version_id"], row["canonical_key"]].append(dict(row))

    pool, checked = {}, 0
    known, feasible = defaultdict(set), defaultdict(set)
    for row in cursor.execute("""
        SELECT version_id,model_id,category,brand,model_name,variant_label,switch_name_norm,
               price_min_fen,price_max_fen,price_basis,unknown_core_fields_json,data_tier
        FROM product_versions JOIN product_models USING(model_id,category)
        WHERE category=? ORDER BY version_id""", (plan.category,)):
        checked += 1
        version_id = row["version_id"]
        masked = set(json.loads(row["unknown_core_fields_json"]))
        missing, matched = [], []
        conflict = False
        # 即使当前版本已违反某个条件，仍可能为另一个条件提供全品类唯一的命中证据。
        for key, wanted in constraints.items():
            rows = evidence.get((version_id, key), [])
            if key == "color_family" and color_filter:
                outcome, hits = _check_colors(row, wanted, [] if key in masked else rows)
                # 明确选择配色时必须有对应文字；缺少配色证据也不能算作联合测量。
                if outcome is None:
                    conflict = True
                    continue
            elif key in masked:
                missing.append(key)
                continue
            else:
                outcome, hits = _check_field(row, key, wanted, rows)
            if outcome is None:
                missing.append(key)
                continue
            known[key].add(version_id)
            if outcome:
                feasible[key].add(version_id)
                matched.extend(hits)
            else:
                conflict = True
        if conflict or (missing and not (lenient and row["data_tier"] == "experimental_v3")):
            continue
        pool[version_id] = _candidate(row, missing, matched)

    # 单字段有明确证据却全部冲突时拒绝。全品类未采集的字段仍走未知策略。
    if not pool or known.keys() - feasible.keys():
        return checked, {}
    if joint_feasibility and len(constraints) >= 2 and all(item.missing for item in pool.values()):
        # 只有同版测过整个子集才可据此拒答。限制阶数，避免宽表的全幂集枚举。
        for size in range(2, min(len(known), 6) + 1):
            for subset in combinations(known, size):
                if (set.intersection(*(known[k] for k in subset))
                        and not set.intersection(*(feasible[k] for k in subset))):
                    return checked, {}
    return checked, pool


def _explain(db, item, terms):
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    rows = cursor.execute("""
        SELECT facet,text,quote,source_bvid,source_ts,inherited_from_model
        FROM version_narratives WHERE version_id=? AND facet!='competitor_or_noise'
        ORDER BY inherited_from_model,narrative_id""", (item.card["version_id"],))
    if terms:
        snippets = sorted((dict(row) for row in rows),
                          key=lambda r: len(terms.intersection(tokens(r["text"]))), reverse=True)[:3]
    else:
        snippets = [dict(row) for row in rows.fetchmany(3)]
    return dict(item.card, scores=item.scores,
                matched_evidence=dict(attributes=item.attributes, narratives=snippets))


def _lexical(pool, text, bm25_cache=None):
    corpus = [item.doc_tokens or tuple(tokens(item.doc)) for item in pool.values()]
    query = tokens(text)
    terms = set(query)
    # 小池中高频词 IDF 可能为负，两篇中各自独有的词 IDF 为零。同分看实际命中量。
    if any(corpus):
        cache_key = tuple((key, item.digest) for key, item in pool.items()) if bm25_cache is not None else None
        index = bm25_cache.get(cache_key) if cache_key is not None else None
        if index is None:
            index = BM25Okapi(corpus, epsilon=0)
            if cache_key is not None:
                bm25_cache[cache_key] = index
                if len(bm25_cache) > 16:
                    bm25_cache.popitem(last=False)
        else:
            bm25_cache.move_to_end(cache_key)
        scores = index.get_scores(query)
    else:
        scores = [0.] * len(pool)
    overlap = {}
    for (key, item), words, score in zip(pool.items(), corpus, scores, strict=True):
        item.scores["bm25"] = float(score)
        overlap[key] = sum(word in terms for word in words)
    return overlap


class _VectorIndex:
    """模型名与正文摘要构成复合主键。SQLite 事务原子提交，缓存中没有查询和文档正文。"""

    def __init__(self, encoder, model_name, cache_path, *, batch_size=20):
        if type(batch_size) is not int or batch_size < 1:
            raise ValueError("向量批大小必须为正整数")
        self.batch_size = batch_size
        self.encoder = encoder
        self.model = model_name or getattr(encoder, "model", None) or getattr(encoder, "model_name", None)
        self.path = Path(cache_path) if cache_path and self.model else None
        self.lock = asyncio.Lock()

    def _cache(self, digests, updates=None):
        if not self.path:
            return {}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS embeddings(
                model TEXT, digest TEXT, vector BLOB NOT NULL, PRIMARY KEY(model,digest))""")
            if updates is not None:
                db.executemany("INSERT OR REPLACE INTO embeddings VALUES (?,?,?)",
                               [(self.model, key, np.asarray(v, dtype="<f8").tobytes())
                                for key, v in updates.items()])
                return {}
            rows = db.execute("""SELECT digest,vector FROM embeddings WHERE model=?
                              AND digest IN (SELECT value FROM json_each(?))""",
                              (self.model, json.dumps(list(digests))))
            return {key: np.frombuffer(blob, dtype="<f8").tolist() for key, blob in rows}

    async def score(self, pool, text):
        if not self.encoder:
            raise RuntimeError("向量服务未配置")
        docs = {item.digest: item.doc for item in pool.values()}
        async with self.lock:
            cached = await asyncio.to_thread(self._cache, docs)
            missing = [key for key in docs if key not in cached]
            # 每块独立提交。超时或限流只丢失当前块，下次按摘要续传。
            for start in range(0, len(missing), self.batch_size):
                chunk = missing[start:start + self.batch_size]
                vectors = await self.encoder.encode([docs[key] for key in chunk])
                updates = dict(zip(chunk, validate_vectors(vectors, len(chunk)), strict=True))
                await asyncio.to_thread(self._cache, docs, updates)
                cached.update(updates)
        query, = validate_vectors(await self.encoder.encode([text]), 1)
        vectors = [cached[item.digest] for item in pool.values()]
        validate_vectors([query, *vectors], len(pool) + 1)
        matrix = np.asarray(vectors, dtype=float)
        similarity = (matrix @ query) / (np.linalg.norm(matrix, axis=1) * np.linalg.norm(query))
        if not np.isfinite(similarity).all():
            raise ValueError("余弦相似度无效")
        for item, score in zip(pool.values(), similarity, strict=True):
            item.scores["vector"] = float(score)


async def _rerank(ranker, query, documents):
    """共享客户端在失败时静默返回原序。仅对它观察本次响应，以区分真正的原序成功。"""
    size = len(documents)
    if ranker is None:
        raise RuntimeError("重排服务未配置")
    if getattr(ranker.rank, "__func__", None) is Reranker.rank:
        task = asyncio.current_task()
        response = None

        async def observe(received):
            nonlocal response
            if asyncio.current_task() is task:
                response = received

        hooks = (await ranker.client()).event_hooks["response"]
        hooks.append(observe)
        try:
            order = await ranker.rank(query, documents, size)
        finally:
            hooks.remove(observe)
        if response is None or not response.is_success:
            raise RuntimeError("重排服务不可用")
        if order == list(range(size)):
            payload = response.json()
            indices = [r["index"] for r in payload.get("output", payload)["results"]]
            if indices != order or any(type(i) is not int for i in indices):
                raise ValueError("上游重排编号无效")
    else:
        order = await ranker.rank(query, documents, size)
    if any(type(i) is not int for i in order) or sorted(order) != list(range(size)):
        raise ValueError("重排结果不是完整排列")
    return order


def _ordinal_scores(order, pool, channel):
    # RRF 和重排只提供顺序。final 同样用全池倒序名次分，各通道的原始分数单独保留。
    for i, key in enumerate(order):
        pool[key].scores[channel] = float(len(order) - i)


async def _inline(function, *args):
    """测试或外部注入的普通 SQLite 连接只能在其创建线程访问。"""
    return function(*args)


class ProductRecallEngine:
    """传入 SQLite 连接或文件路径。默认离线，live=True 才装配环境中的服务。

    await engine.recall(text, category, mode=...) 或直接传入同一个 QueryPlan。
    调用方拥有注入的连接和提供方。引擎打开的资源用 await engine.aclose() 释放。
    无 model 或 model_name 属性的自定义编码器需显式传入 model_name 才启用磁盘缓存。
    """

    def __init__(self, db: sqlite3.Connection | str | Path = _LOCAL / "catalog_v3.db", *,
                 encoder: Encoder | None = None, reranker: Ranker | None = None,
                 model_name: str | None = None, cache_path=_LOCAL / "embeddings_cache.sqlite3",
                 parser: QueryParser | None = None, live=False, lenient_unknown_pass=True,
                 joint_feasibility: bool = False, vector_timeout=30., rerank_timeout=1.5,
                 rerank_top_k: int = 20, rerank_max_chars: int = 350, excluded_ids=()):
        if type(rerank_top_k) is not int or rerank_top_k < 1:
            raise ValueError("rerank_top_k 必须为正整数")
        if type(rerank_max_chars) is not int or rerank_max_chars < 0:
            raise ValueError("rerank_max_chars 必须为非负整数")
        self._owns_db = not isinstance(db, sqlite3.Connection)
        self.db = sqlite3.connect(Path(db).resolve().as_uri() + "?mode=ro", uri=True) if self._owns_db else db
        self._owned = []
        if parser is None:
            parser = QueryParser(self.db, live=live)
            self._owned.append(parser)
        if live and encoder is None:
            encoder = Embeddings.configured()
            if encoder:
                self._owned.append(encoder)
        if live and reranker is None:
            reranker = Reranker.configured()
            if reranker:
                self._owned.append(reranker)
        self.parser = parser
        self.index = _VectorIndex(encoder, model_name, cache_path)
        self.reranker = reranker
        self.lenient = lenient_unknown_pass
        self.joint_feasibility = joint_feasibility
        self.vector_timeout = vector_timeout
        self.rerank_timeout = rerank_timeout
        self.rerank_top_k = rerank_top_k
        self.rerank_max_chars = rerank_max_chars
        self.excluded_ids = frozenset(excluded_ids)
        self._category_docs: dict[str, dict[str, _DocEntry]] = {}
        self._doc_by_digest: dict[str, _DocEntry] = {}
        self._bm25_cache: OrderedDict[tuple, BM25Okapi] = OrderedDict()

    async def aclose(self):
        if self._owns_db:
            self.db.close()
        for client in self._owned:
            await client.aclose()

    def _load_category_docs(self, category: str) -> dict[str, _DocEntry]:
        cached = self._category_docs.get(category)
        if cached is not None:
            return cached
        entries: dict[str, _DocEntry] = {}
        for key, structured, longtail, full, digest in self.db.execute("""
                SELECT version_id,doc_structured_text,doc_longtail_text,doc_full_text,doc_sha256
                FROM version_search_docs JOIN product_versions USING(version_id)
                WHERE category=?""", (category,)):
            entry = self._doc_by_digest.get(digest)
            if entry is None:
                entry = _DocEntry(structured or "", longtail or "", full or "", digest or "",
                                  tuple(tokens(full or "")))
                if digest:
                    self._doc_by_digest[digest] = entry
            entries[key] = entry
        self._category_docs[category] = entries
        return entries

    def _populate_docs(self, category: str, pool: dict[str, _Candidate]):
        if self._owns_db:
            entries = self._load_category_docs(category)
            for key, item in pool.items():
                if entry := entries.get(key):
                    item.doc = entry.full
                    item.structured = entry.structured
                    item.longtail = entry.longtail
                    item.digest = entry.digest
                    item.doc_tokens = entry.tokens
            return
        missing: list[str] = []
        for key, digest in self.db.execute("""
                SELECT version_id,doc_sha256 FROM version_search_docs
                WHERE version_id IN (SELECT value FROM json_each(?))""", (json.dumps(list(pool)),)):
            entry = self._doc_by_digest.get(digest)
            if entry is None:
                missing.append(key)
            else:
                item = pool[key]
                item.doc = entry.full
                item.structured = entry.structured
                item.longtail = entry.longtail
                item.digest = entry.digest
                item.doc_tokens = entry.tokens
        if not missing:
            return
        for key, structured, longtail, full, digest in self.db.execute("""
                SELECT version_id,doc_structured_text,doc_longtail_text,doc_full_text,doc_sha256
                FROM version_search_docs
                WHERE version_id IN (SELECT value FROM json_each(?))""", (json.dumps(missing),)):
            entry = self._doc_by_digest.get(digest)
            if entry is None:
                entry = _DocEntry(structured or "", longtail or "", full or "", digest or "",
                                  tuple(tokens(full or "")))
                if digest:
                    self._doc_by_digest[digest] = entry
            item = pool[key]
            item.doc = entry.full
            item.structured = entry.structured
            item.longtail = entry.longtail
            item.digest = entry.digest
            item.doc_tokens = entry.tokens

    def _prepare(self, plan, mode, lenient_unknown_pass, joint_feasibility):
        lenient = self.lenient if lenient_unknown_pass is None else lenient_unknown_pass
        joint = self.joint_feasibility if joint_feasibility is None else joint_feasibility
        checked, pool = _filter(self.db, plan, lenient, joint)
        # 排除项不进入向量请求，也不占用有限的重排名额。
        for key in self.excluded_ids:
            pool.pop(key, None)
        text = " ".join(plan.soft_query_facets).strip() or plan.raw_query
        if pool and mode != "rule":
            self._populate_docs(plan.category, pool)
        return checked, pool, text

    def probe(self, plan: QueryPlan) -> list[dict]:
        """反事实计数和澄清只取严格匹配的编号与本地分数，不加载逐版解释或外部服务。"""
        mode = "bm25" if plan.raw_query else "rule"
        _, pool, text = self._prepare(plan, mode, False, True)
        return [dict(version_id=key, scores=pool[key].scores) for key in self._order(pool, text, mode)]

    def _semantic_order(self, pool, text, mode):
        if not pool or mode == "rule":
            return list(pool)

        def vector(key):
            return pool[key].scores["vector"]

        if mode == "vector":
            return sorted(pool, key=vector, reverse=True)
        overlap = _lexical(pool, text, self._bm25_cache)

        def lexical(key):
            return pool[key].scores["bm25"], overlap[key]

        if mode == "bm25":
            return sorted(pool, key=lexical, reverse=True)

        # 单通道平分时另一通道决定次序，最后以稳定的 version_id 消解平分。
        bm = sorted(pool, key=lambda k: (lexical(k), vector(k)), reverse=True)
        vec = sorted(pool, key=lambda k: (vector(k), lexical(k)), reverse=True)
        order = rrf_fuse([bm, vec])
        _ordinal_scores(order, pool, "rrf")
        return order

    def _order(self, pool, text, mode):
        order = self._semantic_order(pool, text, mode)
        order.sort(key=lambda key: len(pool[key].missing))
        return order

    def _response(self, plan, mode, top_k, start, checked, pool, text, order, reason=None):
        _ordinal_scores(order, pool, "final")
        unknown = sum(bool(item.missing) for item in pool.values())
        terms = set(tokens(text)) if plan.soft_query_facets or not plan.hard_constraints else set()
        results = [_explain(self.db, pool[key], terms) for key in order[:top_k]]
        return RecallResponse(query_plan=plan, mode=mode, checked=checked,
                              hard_matched_total=len(pool) - unknown, unknown_passed_total=unknown,
                              rejected_total=checked - len(pool), degraded=bool(reason), degrade_reason=reason,
                              latency_ms=(time.perf_counter() - start) * 1000, results=results)

    def recall_sync(self, plan: QueryPlan, *, mode="bm25", top_k=10, lenient_unknown_pass=None,
                    joint_feasibility: bool | None = None) -> RecallResponse:
        """已解析的主站条件可直接走离线召回，不创建或嵌套事件循环。"""
        start = time.perf_counter()
        if mode not in ("rule", "bm25") or top_k < 0:
            raise ValueError("离线召回模式或 top_k 无效")
        checked, pool, text = self._prepare(plan, mode, lenient_unknown_pass, joint_feasibility)
        order = self._order(pool, text, mode)
        return self._response(plan, mode, top_k, start, checked, pool, text, order)

    async def recall(self, query: str | QueryPlan, category: str | None = None, *,
                     mode="hybrid", top_k=10, lenient_unknown_pass=None,
                     joint_feasibility: bool | None = None, run_sync=_inline) -> RecallResponse:
        start = time.perf_counter()
        if mode not in _MODES or top_k < 0:
            raise ValueError("召回模式或 top_k 无效")
        if isinstance(query, QueryPlan):
            if category is not None and category != query.category:
                raise ValueError("品类与查询计划不一致")
            plan = query
        else:
            if not category:
                raise ValueError("文本查询必须指定品类")
            plan = await self.parser.parse(query, category)
        checked, pool, text = await run_sync(self._prepare, plan, mode, lenient_unknown_pass, joint_feasibility)
        reason = None
        if pool and mode not in ("rule", "bm25"):
            try:
                async with asyncio.timeout(self.vector_timeout):
                    await self.index.score(pool, text)
            except Exception as exc:
                reason = f"vector_{type(exc).__name__} -> bm25"
        order = await run_sync(self._order, pool, text, "bm25" if reason else mode)
        # 稳定分层，先分配重排名额，重排后仍只允许同一缺失数内部换位。
        if order and mode == "hybrid_rerank" and not reason:
            head = order[:self.rerank_top_k]
            documents = [
                build_compact_rerank_doc(pool[k].structured, pool[k].longtail, text, max_chars=self.rerank_max_chars)
                if self.rerank_max_chars > 0 else pool[k].doc
                for k in head
            ]
            try:
                async with asyncio.timeout(self.rerank_timeout):
                    indices = await _rerank(self.reranker, text, documents)
                reranked = [head[i] for i in indices]
                _ordinal_scores(reranked, pool, "rerank")
                order[:len(head)] = sorted(reranked, key=lambda key: len(pool[key].missing))
            except Exception as exc:
                reason = f"rerank_{type(exc).__name__} -> hybrid"
        return await run_sync(self._response, plan, mode, top_k, start, checked, pool, text, order, reason)
