"""只读 V3 台账。保留版本级证据，复用主站的推荐、备选和对比契约。"""

import asyncio
import hashlib
import json
import os
import re
import sqlite3
import stat
from collections import defaultdict
from contextlib import closing, contextmanager
from copy import deepcopy
from pathlib import Path
from threading import Event

from anyio.from_thread import start_blocking_portal

from backend.application.catalog import CatalogQueryUseCase
from backend.domain.catalog import SearchCriteria, difference
from backend.domain.contracts import TurnDeadline
from backend.experimental_v3.media_appearance import make_appearance
from backend.experimental_v3.media_manifest import load_manifest, resolve_entry, validate_media_name
from backend.experimental_v3.normalize import compact, switch_name
from backend.experimental_v3.recall import ProductRecallEngine, QueryPlan
from backend.experimental_v3.schema import KEYBOARD_SCHEMA, load_schema
from backend.infrastructure.retrieval import Embeddings, Reranker, tokens


_FACETS = {"sound_impression": "soundImpression", "pros": "pros", "cons": "cons"}
_FIELDS = {
    "numpad": "has_numpad", "quiet": "quiet_flag", "switchType": "switch_type",
    "caseMaterial": "case_material", "mountStructure": "mount_structure",
    "hasKnob": "has_knob", "hasScreen": "has_screen", "connectivity": "connectivity",
}


def _check_cancelled(cancelled=None, deadline: TurnDeadline | None = None):
    if deadline and deadline.is_expired():
        raise TimeoutError("商品召回超时")
    if cancelled and cancelled():
        raise asyncio.CancelledError


@contextmanager
def _readonly(uri, cancelled=None, deadline=None):
    """每轮独占一个只读连接。查询中途由 SQLite 虚拟机回调检查，不等整句 SQL 完成。"""
    _check_cancelled(cancelled, deadline)

    def abort():
        return bool((deadline and deadline.is_expired()) or (cancelled and cancelled()))

    with closing(sqlite3.connect(uri, uri=True, check_same_thread=False)) as db:
        db.row_factory = sqlite3.Row
        if cancelled or deadline:
            db.set_progress_handler(abort, 100)
        try:
            yield db
        except sqlite3.OperationalError as exc:
            if getattr(exc, "sqlite_errorcode", None) != sqlite3.SQLITE_INTERRUPT:
                raise
            if deadline and deadline.is_expired():
                raise TimeoutError("商品召回超时") from exc
            raise asyncio.CancelledError from exc


def is_media_file(path: Path) -> bool:
    """仅接受原路径下的常规文件，拒绝目录跳转、符号链接和硬链接。"""
    try:
        if path.resolve(strict=True) != path:
            return False
        info = path.stat()
        return stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    except (OSError, ValueError, RuntimeError):
        return False


def _image_url(directory, kind, sha):
    name = f"{sha}.webp"
    if directory and validate_media_name(name) and is_media_file(directory / kind / name):
        return f"/api/v1/media/v3/{kind}/{name}"


def _same_version(clip, version):
    """台账行是录音归属的依据，切段若另有冲突或待归属标记则停用。"""
    if not isinstance(clip, dict) or clip.get("needs_attribution"):
        return False
    if clip.get("attribution_status") in ("unattributed", "multi_switch_ambiguous"):
        return False
    if clip.get("version_id", version["version_id"]) != version["version_id"]:
        return False
    attributed = clip.get("attributed_switch")
    if not attributed:
        return True
    return isinstance(attributed, str) and compact(switch_name(attributed)) == compact(
        switch_name(version["switch_name_norm"] or "")
    )


def _clip_file(clip, directory, root):
    """优先取按摘要打包的音频。原始切段必须位于显式允许的目录内。"""
    if not isinstance(clip.get("path", ""), str):
        return None
    path = Path(clip.get("path", ""))
    ext = path.suffix.lower()
    digest = clip.get("sha256") or path.stem
    packed_ext = str(clip.get("ext") or ext or "wav").lower().lstrip(".")
    name = f"{digest}.{packed_ext}"
    if directory and isinstance(digest, str) and packed_ext != "webp" and validate_media_name(name):
        packed = directory / "audio" / name
        if is_media_file(packed):
            return name, packed
    if not root or ".." in path.parts or ext == ".webp" or not validate_media_name("0" * 64 + ext):
        return None
    source = root / path
    if not source.is_relative_to(root):
        return None
    relative = source.relative_to(root)
    # is_media_file 要求解析后的路径与原路径完全相同，故解析后也必须在根目录内。
    if any(":" in part for part in relative.parts) or not is_media_file(source):
        return None
    return hashlib.sha256(relative.as_posix().encode()).hexdigest() + ext, source


def _constraints(c):
    hard = {key: getattr(c, field) for field, key in _FIELDS.items() if getattr(c, field) is not None}
    if c.material:
        hard["keycap_material"] = c.material.casefold()
    if c.minFen is not None or c.maxFen is not None:
        hard["price_fen"] = {"min": c.minFen, "max": c.maxFen}
    if c.colors:
        hard["color_family"] = c.colors
    if c.layout:
        layout = compact(c.layout).removesuffix("%")
        layout = {"tkl": "87", "全尺寸": "100"}.get(layout, layout)
        # 台账也保留以键数记录的全尺寸配列。
        if layout == "100":
            hard["layout_pct"] = [100, 101, 104, 108]
        else:
            hard["layout_pct"] = int(layout) if layout.isdecimal() and len(layout) <= 3 else []
    if c.wireless:
        wanted = "wireless" if c.wireless == "must" else "wired_only"
        if c.connectivity and (c.connectivity == "wired_only") != (wanted == "wired_only"):
            hard["connectivity"] = []
        else:
            hard.setdefault("connectivity", wanted)
    return hard


def _specs(version, fields, attributes):
    masked = set(json.loads(version["unknown_core_fields_json"]))
    core, tail = {}, {}
    # 查询按版本专属证据优先排列。被导入器明确屏蔽的共享属性不可复活。
    for row in attributes:
        key, raw = row["canonical_key"], row["value_raw"]
        if key is None:
            if len(tail) < 60 and raw.strip() and row["raw_key"].strip():
                tail[row["raw_key"].strip(), raw.strip()] = None
            continue
        if key in masked or key in core or key not in fields:
            continue
        value = row["value_norm_str"]
        if value is None:
            value = row["value_norm_num"]
        if fields[key].value_type == "bool":
            value = {"true": True, "false": False, 0: False, 1: True}.get(value)
        core[key] = (value, raw)
    result = {}
    for key, field in fields.items():
        value, raw = core.get(key, (None, None))
        if key == "price_fen":
            value = version["price_min_fen"]
        if key == "switch_name" and version["switch_name_norm"]:
            value = version["switch_name_norm"]
        result[key] = dict(labelZh=field.label_zh, value=value, raw=raw,
                           unit=field.canonical_unit, unknown=value is None)
    return result, [dict(key=k, value=v) for k, v in tail]


def _highlight(card, evidence, query):
    if query:
        terms = set(tokens(query))
        needle = compact(query)
        version_id = compact(card["versionId"])
        if needle == version_id or (needle.isascii() and version_id.startswith(needle)):
            return f"版本编号：{card['versionId']}"
        lines = [row["text"] for row in evidence["narratives"]]
        lines.extend(f"{r['key']}：{r['value']}" for r in card["longTailSpecs"])
        lines.extend(f"{s['labelZh']}：{s['raw']}" for s in card["coreSpecs"].values() if s["raw"])
        lines.append(card["name"])

        def overlap(line):
            return needle in compact(line), len(terms.intersection(tokens(line)))

        best = max(lines, key=overlap)
        if any(overlap(best)):
            return best
    if evidence["attributes"]:
        labels = dict.fromkeys(f"{card['coreSpecs'][a['canonical_key']]['labelZh']}：{a['value_raw']}"
                               for a in evidence["attributes"])
        return "，".join(list(labels)[:2])
    notes = card["narratives"]
    default = notes["soundImpression"] or notes["pros"]
    return default[0]["text"] if default else ""


class _Version:
    """主站语音指代和固定版本对比均通过 by_id 读取同一张卡。"""

    category = "keyboard"
    simulated = False
    curve = None

    def __init__(self, card, media_dir, entry, clip_paths, search_doc):
        self._card = card
        self._media = media_dir
        self._studio_sha = entry.get("studio_render_sha")
        self._photo_sha = entry.get("selected_photo_sha")
        self._clip_paths = clip_paths
        self.versionId = card["versionId"]
        self.name = card["name"]
        self.search_text = compact(self.name)
        self.search_id = compact(self.versionId)
        self.search_doc = compact(search_doc or "")
        self.spec_values = [compact(s["value"]) for s in card["longTailSpecs"]]
        self.spec_values.extend(compact(s["raw"]) for s in card["coreSpecs"].values() if s["raw"])
        self.quiet = card["quiet"]
        self.price = card["priceFen"]

    def playable_clips(self):
        # 启动后媒体也可能被移走，筛选和出卡使用相同的可用性检查。
        return [c for c in self._card["audioClips"] if is_media_file(self._clip_paths[c["id"]])]

    def present(self, criteria, recall_card=None, query=""):
        card = deepcopy(self._card)
        core = card["coreSpecs"]
        hard = _constraints(criteria)
        if recall_card is None:
            missing = [key for key in hard if core[key]["unknown"]]
            evidence = dict(attributes=[], narratives=[])
        else:
            missing = [key for key in hard if f"{key} 未知" in recall_card["unknown_warnings"]]
            evidence = recall_card["matched_evidence"]
        # 启动后媒体也可能被移走或替换，出卡和实际下载时都重新检查。
        studio = _image_url(self._media, "studio", self._studio_sha)
        photo = _image_url(self._media, "photos", self._photo_sha)
        clips = self.playable_clips()
        summary = _highlight(card, evidence, query)
        return dict(card, photo=studio or photo, studioRenderUrl=studio, realPhotoUrl=photo,
                    photoLevel=card["photoLevel"] if photo else "none",
                    audioClips=deepcopy(clips), recording=clips[0]["url"] if clips else None,
                    matchTier="lenient_unknown" if missing else "confirmed",
                    matchSummary=summary if len(summary) <= 72 else summary[:71] + "…",
                    matchedEvidence=evidence,
                    unknownWarnings=[f"{core[key]['labelZh']}未知，待确认" for key in missing])


class CatalogV3UseCase(CatalogQueryUseCase):
    catalog_mode = "v3"

    def __init__(self, db_path, *, media_dir=None, audio_root=None,
                 embeddings: Embeddings | None = None, reranker: Reranker | None = None):
        path = Path(db_path).resolve()
        self._uri = path.as_uri() + "?mode=ro"
        self._embeddings, self._reranker = embeddings, reranker
        self.clip_paths: dict[str, Path] = {}
        self._media = Path(media_dir).resolve() if media_dir else None
        audio_root = audio_root or os.getenv("KEYMIND_AUDIO_V3_ROOT") or r"E:\keymind_intake_v3\derived"
        self._audio = Path(audio_root).resolve() if Path(audio_root).is_dir() else None
        manifest = load_manifest(self._media) if self._media else {"entries": {}}
        with _readonly(self._uri) as db:
            versions = list(self._load_versions(db, manifest))
        with path.open("rb") as source:
            revision = "v3-" + hashlib.file_digest(source, "sha256").hexdigest()[:16]
        super().__init__(revision, versions)
        self._unpriced = frozenset(v.versionId for v in versions if type(v.price) is not int or v.price <= 0)

    def _clips(self, version):
        clips = []
        for clip in json.loads(version["audio_clips_json"]) or []:
            if not _same_version(clip, version):
                continue
            found = _clip_file(clip, self._media, self._audio)
            if not found:
                continue
            clip_id, path = found
            self.clip_paths[clip_id] = path
            clips.append(dict(id=clip_id, label=clip.get("label") or f"实录 {len(clips) + 1}",
                              url=f"/api/v1/media/v3/clips/{clip_id}",
                              durationSec=clip.get("duration_sec"), sourceBvid=clip.get("source_bvid") or clip.get("source_id"),
                              startSec=clip.get("start_sec"), endSec=clip.get("end_sec")))
        return clips

    def _load_versions(self, db, manifest):
        schema = load_schema(db, "keyboard")
        fields = {key: schema.get(key, spec) for key, spec in KEYBOARD_SCHEMA.items()}
        attributes, notes = defaultdict(list), defaultdict(list)
        for row in db.execute("""
            SELECT version_id,canonical_key,raw_key,value_raw,value_norm_num,value_norm_str
            FROM version_attributes ORDER BY inherited_from_model,attr_id"""):
            attributes[row["version_id"]].append(row)
        for row in db.execute("""
            SELECT version_id,facet,text,quote,source_bvid,source_ts FROM version_narratives
            WHERE facet IN ('sound_impression','pros','cons') ORDER BY inherited_from_model,narrative_id"""):
            notes[row["version_id"]].append(row)
        for version in db.execute("""
            SELECT v.*,brand,model_name,doc_full_text FROM product_versions v
            JOIN product_models USING(model_id,category)
            LEFT JOIN version_search_docs USING(version_id)
            WHERE v.category='keyboard' ORDER BY version_id"""):
            key, model = version["version_id"], version["model_id"]
            brand, name, label = version["brand"], version["model_name"], version["variant_label"]
            title = name if compact(name).startswith(compact(brand)) else f"{brand} {name}"
            specs, tail = _specs(version, fields, attributes.pop(key, []))
            values = {k: spec["value"] for k, spec in specs.items()}
            narratives = {k: [] for k in _FACETS.values()}
            for row in notes.pop(key, []):
                narratives[_FACETS[row["facet"]]].append(dict(
                    text=row["text"], quote=row["quote"], sourceBvid=row["source_bvid"], sourceTs=row["source_ts"]))
            color = values["color_family"]
            entry, level = resolve_entry(manifest, model, color)
            entry = entry or {}
            appearance = entry.get("appearance_3d") or make_appearance(values, color, name)
            clips = self._clips(version)
            price, basis = version["price_min_fen"], version["price_basis"]
            layout, connection = values["layout_pct"], values["connectivity"]
            yield _Version(dict(
                versionId=key, name=f"{title} · {label}" if label else title, category="keyboard",
                color=appearance["case_color"], subtotalFen=price, priceFen=price,
                units=1, packSize=1, source=basis, layout=f"{min(layout, 100):g}%" if layout else None,
                wireless=connection != "wired_only" if connection else None, numpad=values["has_numpad"],
                quiet=values["quiet_flag"], switchName=values["switch_name"], colorFamily=color,
                simulated=False,
                modelId=model, brand=brand, modelName=name, variantLabel=label,
                priceMinFen=price, priceMaxFen=version["price_max_fen"], priceBasis=basis,
                coreSpecs=specs, unknownCoreFields=[k for k, s in specs.items() if s["unknown"]],
                longTailSpecs=tail, narratives=narratives, audioClips=clips,
                appearance3d=appearance, photoLevel=level,
            ), self._media, entry, self.clip_paths, version["doc_full_text"])

    def present(self, version_id, criteria, recall_card=None):
        return self.by_id[version_id].present(criteria, recall_card)

    def get_versions(self, ids, criteria=SearchCriteria()):
        return super().get_versions(ids, criteria)

    def compare_versions(self, left_id, right_id, criteria=SearchCriteria()):
        return self.get_versions([left_id, right_id], criteria)

    def _excluded(self, strict, excluded_ids):
        # 浏览保留待核价卡，正式推荐、备选和试算只允许有效整数分。
        return self._unpriced.union(excluded_ids) if strict else frozenset(excluded_ids)

    def _engine(self, db, strict, excluded):
        return ProductRecallEngine(db, joint_feasibility=True, encoder=self._embeddings,
                                   reranker=self._reranker, cache_path=None, lenient_unknown_pass=not strict,
                                   excluded_ids=self._excluded(strict, excluded))

    def _recall(self, plan, top_k, strict, excluded):
        # 仅同步兼容入口需要桥接异步提供方。
        if plan.raw_query and self._embeddings:
            with start_blocking_portal() as portal:
                return portal.call(self.arecall, plan, top_k, strict, excluded)
        with _readonly(self._uri) as db:
            engine = self._engine(db, strict, excluded)
            return engine.recall_sync(plan, mode="bm25" if plan.raw_query else "rule", top_k=top_k)

    async def arecall(self, plan, top_k=10, strict=True, excluded_ids=(), *, cancelled=None, deadline=None):
        """提供方在调用方事件循环执行。数据库阶段串行移至工作线程，取消后先停查询再关连接。"""
        stopped = Event()

        def abort():
            return stopped.is_set() or (cancelled and cancelled())

        async def run_sync(function, *args):
            _check_cancelled(abort, deadline)
            work = asyncio.create_task(asyncio.to_thread(function, *args))
            try:
                return await asyncio.shield(work)
            except asyncio.CancelledError:
                stopped.set()
                db.interrupt()
                await asyncio.gather(work, return_exceptions=True)
                raise

        mode = "bm25" if plan.raw_query else "rule"
        if plan.raw_query and self._embeddings:
            mode = "hybrid_rerank" if self._reranker else "hybrid"
        with _readonly(self._uri, abort, deadline) as db:
            engine = self._engine(db, strict, excluded_ids)
            async with asyncio.timeout(deadline.remaining() if deadline else None):
                return await engine.recall(plan, mode=mode, top_k=top_k, run_sync=run_sync)

    def _order(self, ids, criteria):
        descending = criteria.preference == "price_desc" and not criteria.equalPriorityGroups

        def price(key):
            amount = self.by_id[key].price
            return amount is None, -(amount or 0) if descending else amount

        def quiet(key):
            value = self.by_id[key].quiet
            return value is None, value is False

        if criteria.equalPriorityGroups and ids:
            ids.sort(key=quiet)
            cheapest = min(ids, key=price)
            if cheapest != ids[0]:
                ids.remove(cheapest)
                ids.insert(1, cheapest)
        elif criteria.preference:
            ids.sort(key=quiet if criteria.preference == "quiet" else price)

    def _text_hits(self, rows, query, degraded=False):
        """从全量硬条件合格池中选出有检索依据的版本，同级保留召回顺序。"""
        needle = compact(query)
        terms = {word for word in tokens(query) if len(word) >= 2}
        codes = {w for w in terms if re.search("[a-z]", w) and re.search("[0-9]", w)}
        hits = {}
        for rank, row in enumerate(rows):
            key = row["version_id"]
            version = self.by_id[key]
            if needle in version.search_text or needle in version.search_id:
                priority = (0, 0)
            elif size := min((len(v) for v in version.spec_values if needle in v), default=0):
                # 简短的规格值（例如 TFT 彩屏）优先于仅在大段描述中提到的词。
                priority = (1, size)
            else:
                doc = version.search_doc
                if any(code not in doc for code in codes):
                    continue
                scores = row["scores"]
                # 单字碰撞也有正分，而小池或高频词的完整命中可能恰为零分。
                lexical = needle in doc or (
                    scores["bm25"] > 0 and sum(w in doc for w in terms) >= 2
                )
                # 沿用知识检索的余弦阈值，只纳入混合召回前 20 条中的语义命中。
                semantic = (not degraded and rank < 20
                            and scores["vector"] is not None and scores["vector"] >= 0.62)
                if not (lexical or semantic):
                    continue
                priority = (2, 0)
            hits[key] = priority
        return sorted(hits, key=hits.get)

    def _plan(self, category, criteria, query):
        # 仅完整版本编号直达，仍须通过硬条件和排除项。
        term = compact(query)
        direct = {key for key, v in self.by_id.items() if term == v.search_id} if term else set()
        text = "" if direct else query
        plan = QueryPlan(text, category, _constraints(criteria), [text] if text else [])
        if category != "keyboard" or not (plan.hard_constraints or text):
            plan = None
        return plan, direct

    def _probe_ids(self, category, criteria, *, query="", excluded_ids=(), cancelled=None, deadline=None):
        _check_cancelled(cancelled, deadline)
        if category != "keyboard":
            return []
        plan, direct = self._plan(category, criteria, query.strip())
        pool = self.by_id
        if plan:
            with _readonly(self._uri, cancelled, deadline) as db:
                rows = self._engine(db, True, excluded_ids).probe(plan)
            pool = self._text_hits(rows, plan.raw_query) if plan.raw_query else (r["version_id"] for r in rows)
        excluded = () if plan else self._excluded(True, excluded_ids)
        return [key for key in pool if key not in excluded and (not direct or key in direct)]

    def count_matches(self, category, criteria, **kwargs):
        return len(self._probe_ids(category, criteria, **kwargs))

    def candidates(self, category, criteria, **kwargs):
        result = []
        for key in self._probe_ids(category, criteria, **kwargs):
            card = self.by_id[key]._card
            result.append(dict(versionId=key, priceFen=card["priceFen"], layout=card["layout"],
                               wireless=card["wireless"], quiet=card["quiet"],
                               switchType=card["coreSpecs"]["switch_type"]["value"]))
        return result

    def _limit(self, criteria, query, page, formal):
        # 后续需要过滤或重排时取回全池，否则仅返回当前页所需的逐版证据。
        if query or criteria.preference or criteria.equalPriorityGroups:
            return len(self.by_id)
        return 3 if formal else page * 12

    def _search(self, category, c, page, formal, excluded=(), *, query=""):
        query = query.strip()
        plan, direct = self._plan(category, c, query)
        limit = self._limit(c, query, page, formal)
        response = self._recall(plan, limit, formal, excluded) if plan else None
        return self._result(category, c, page, formal, excluded, query, direct, response)

    async def _asearch(self, category, c, page, formal, query, excluded, cancelled, deadline):
        _check_cancelled(cancelled, deadline)
        query = query.strip()
        plan, direct = self._plan(category, c, query)
        limit = self._limit(c, query, page, formal)
        response = (await self.arecall(plan, limit, formal, excluded, cancelled=cancelled, deadline=deadline)
                    if plan else None)
        _check_cancelled(cancelled, deadline)
        return self._result(category, c, page, formal, excluded, query, direct, response)

    async def abrowse(self, category, criteria, page=1, query="", *, excluded_ids=(), cancelled=None, deadline=None):
        return await self._asearch(category, criteria, page, False, query, excluded_ids, cancelled, deadline)

    async def arecommend(self, category, criteria, *, query="", excluded_ids=(), cancelled=None, deadline=None):
        return await self._asearch(category, criteria, 1, True, query, excluded_ids, cancelled, deadline)

    def _result(self, category, c, page, formal, excluded, query, direct, response):
        if category != "keyboard":
            return dict(status="coming_soon", categoryStatus="coming_soon", catalogRevision=self.revision,
                        total=0, checked=0, catalogSize=0, excluded={}, items=[], difference=difference([]))
        start = (page - 1) * 12
        stop = start + (3 if formal else 12)
        if response:
            checked = response.checked
            total = response.hard_matched_total + response.unknown_passed_total
            pool = {row["version_id"]: row for row in response.results}
        else:
            # 无硬条件的默认列表直接使用启动快照，省去全库逐版读取解释的开销。
            total = checked = len(self.by_id)
            pool = dict.fromkeys(self.by_id)
        candidates = self._text_hits(response.results, query, response.degraded) if query and not direct else pool
        excluded = () if response else self._excluded(formal, excluded)
        ids = [k for k in candidates if k not in excluded and (not direct or k in direct)]
        if query or excluded:
            total = len(ids)
        self._order(ids, c)
        items = [self.by_id[key].present(c, pool[key], query) for key in ids[start:stop]]
        rejected = checked - total
        return dict(status="ok" if total else "empty", categoryStatus="ready",
                    catalogRevision=self.revision, total=total, checked=checked,
                    catalogSize=checked, excluded={"未入选": rejected} if rejected else {},
                    items=items[:2] if formal else items,
                    alternative=items[2] if formal and len(items) > 2 else None,
                    difference=difference(items[:2]))
