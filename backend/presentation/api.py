import asyncio
import inspect
import json
import logging
from contextlib import aclosing, asynccontextmanager, suppress
from dataclasses import asdict
from pathlib import Path
from string import ascii_lowercase, digits
from typing import Annotated, Literal

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from backend.application.catalog import category_label
from backend.application.guard import sanitize_tool_output
from backend.domain.catalog import Category, SearchCriteria
from backend.domain.contracts import MemoryLedger, PreviewHandover
from backend.infrastructure.security import validate_request
from backend.infrastructure.semantic_preview import (
    PreviewSnapshot,
    VoiceCommand,
    knowledge_query_key,
    locate_knowledge_span,
)
from backend.infrastructure.voice_trace import TRACE_ID
from backend.infrastructure.warmup import startup_warmup
from backend.presentation.background_jobs import consume_feedback, enqueue_feedback
from backend.presentation.cache_headers import cache_control_for
from backend.presentation.catalog_options import attach_options
from backend.presentation.http_middleware import install_http_middleware
from backend.presentation.routes_ops import install_ops_routes

TraceId = Annotated[str, Field(pattern=TRACE_ID)]
logger = logging.getLogger(__name__)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Meta(Strict):
    requestId: str = Field(min_length=1, max_length=96)
    criteriaRevision: int = Field(default=0, ge=0)
    viewActionRevision: int = Field(default=0, ge=0)

    def envelope(self):
        return self.model_dump(
            include={"requestId", "criteriaRevision", "viewActionRevision"}
        )


class Browse(Meta):
    category: Category
    criteria: SearchCriteria = SearchCriteria()
    page: int = Field(default=1, ge=1)
    query: str = Field(default="", max_length=800)


class Preview(Browse):
    voiceTraceId: TraceId | None = None
    transcript: str = Field(default="", max_length=2000)
    commandOffset: int = Field(default=0, ge=0, le=2000)
    knowledgeOffset: int = Field(default=0, ge=0, le=2000)
    confirmedCriteria: SearchCriteria | None = None
    locked: list[str] = Field(default=[], max_length=16)
    compareIds: list[str] = Field(default=[], max_length=2)
    isFinal: bool = False


class Versions(Meta):
    versionIds: list[str] = Field(min_length=1, max_length=3)
    compare: bool = False
    criteria: SearchCriteria = SearchCriteria()


class Page(Strict):
    category: Category
    criteria: SearchCriteria = SearchCriteria()
    visibleIds: list[str] = Field(default=[], max_length=2)
    handpickedIds: list[str] = Field(default=[], max_length=2)
    locked: list[str] = Field(default=[], max_length=16)
    focus: str = Field(default="", max_length=48)


class Cancel(Meta):
    sessionId: str = Field(min_length=8, max_length=96)
    reason: str = Field(max_length=64)


class Turn(Meta):
    voiceTraceId: TraceId | None = None
    sessionId: str = Field(min_length=8, max_length=96)
    turnId: str = Field(min_length=1, max_length=96)
    message: str = Field(min_length=1, max_length=2000)
    pageSnapshot: Page
    cursor: int = Field(default=0, ge=0)
    memoryLedger: MemoryLedger | None = None
    previewHandover: PreviewHandover | None = None
    proposalId: str | None = Field(default=None, max_length=96)
    payloadHash: str | None = Field(default=None, max_length=64)


class Feedback(Meta):
    submissionId: str = Field(min_length=1, max_length=96)
    versionId: str
    kind: Literal["missing", "playback", "correction"]
    detail: str = Field(max_length=500)


_DIGITS = {char: i for i, char in enumerate("一二三四五六七八九", 1)}
_CATEGORY_WORDS = {"键盘": "keyboard", "键帽": "keycap", "轴体": "switch", "轴": "switch"}


def _reference_stem(target, category):
    """仅对位置指代逐个去掉尾词，例如“左边的那把键盘”保留“左边”。"""
    suffixes = ("的", "那个", "这个", "那款", "这款", "那把", "这把") + tuple(
        noun
        for noun, kind in _CATEGORY_WORDS.items()
        if category is None or kind == category
    )
    while suffix := next((s for s in suffixes if target.endswith(s)), None):
        target = target.removesuffix(suffix)
    return target


def _ordinal(target, category=None, limit=12):
    stem = _reference_stem(target, category)
    value = "1" if stem == "头一个" else stem.removeprefix("第")
    if value.endswith(("款", "个", "把")):
        value = value[:-1]
    if value.isdecimal():
        index = int(value)
    else:
        left, ten, right = value.replace("两", "二").partition("十")
        if not ten:
            index = _DIGITS.get(left, 0)
        elif (left and left not in _DIGITS) or (right and right not in _DIGITS):
            return 0
        else:
            index = _DIGITS.get(left, 1) * 10 + _DIGITS.get(right, 0)
    return index if 1 <= index <= limit else 0


def _compact(text):
    return "".join(text.casefold().split())


def _mentions(text, reference):
    """核对显式编号或全名的原文边界，避免把 K010 中的 K01 当成有效指代。"""
    alnum = ascii_lowercase + digits
    end = 0
    while (start := text.find(reference, end)) >= 0:
        end = start + len(reference)
        if start and reference[0] in alnum and text[start - 1] in alnum:
            continue
        if end < len(text) and reference[-1] in alnum and text[end] in alnum:
            continue
        return True
    return False


def _voice_target(target, items, compare_items, span_text):
    """序号只查当前预览页，左右只查打开的双列，编号和全名可跨两处。"""
    visible = {v["versionId"]: v for v in items + compare_items}
    if not visible:
        return None
    word = _compact(span_text)
    key = _compact(target)
    ids = [v for k, v in visible.items() if k.casefold() == target.casefold()]
    if ids:
        return ids[0] if len(ids) == 1 and _mentions(word, key) else None
    # 优先扣除更长的完整名称，避免短型号截获带后缀的长型号。
    names = {k: _compact(v["name"]) for k, v in visible.items()}
    matches = [visible[k] for k, name in names.items() if name == key]
    if matches:
        for longer in sorted(names.values(), key=len, reverse=True):
            if len(longer) <= len(key):
                break
            word = word.replace(longer, " ")
        return matches[0] if len(matches) == 1 and _mentions(word, key) else None
    # 只有未命中编号和全名的目标才允许清洗，预览页和有效双列属于同一品类。
    category = (items or compare_items)[0].get("category")
    if key.startswith(("左", "右")):
        side = _reference_stem(key, category)
        if len(compare_items) != 2 or side[1:] not in ("", "边", "侧", "款", "手边"):
            return None
        return compare_items[0 if side[0] == "左" else 1]
    index = _ordinal(key, category, len(items))
    return items[index - 1] if index else None


def _voice_action(catalog, command: VoiceCommand, items, criteria, request: Preview):
    # 缺失、下架、重复或跨品类编号不构成可指代的双列。
    pair = []
    compare_ids = request.compareIds
    if len(set(compare_ids)) == 2 and all(k in catalog.by_id for k in compare_ids):
        left, right = (catalog.by_id[k] for k in compare_ids)
        if left.category == right.category == request.category:
            pair = [left.present(criteria), right.present(criteria)]

    def resolve(target):
        return _voice_target(target, items, pair, command["spanText"])

    start = command["spanStart"]
    span = {"spanStart": start, "spanEnd": command["spanEnd"]}
    if command["cmd"] == "play":
        item = resolve(command["target"])
        if item:
            return {
                **span,
                "kind": "play",
                "versionId": item["versionId"],
                "name": item["name"],
                "actionKey": f"play:{item['versionId']}:{start}",
            }
        message = "未在当前候选里找到要试听的型号，请说页面序号或商品编号。"
    else:
        a, b = map(resolve, command["targets"])
        if (
            a
            and b
            and a["versionId"] != b["versionId"]
            and a["category"] == b["category"]
        ):
            ids = [a["versionId"], b["versionId"]]
            result = catalog.get_versions(ids, criteria)
            return {
                **span,
                "kind": "compare",
                "actionKey": f"compare:{ids[0]}:{ids[1]}:{start}",
                "result": result | {"criteria": asdict(criteria)},
            }
        message = "请指明当前列表中的两款不同商品进行对比。"
    return {
        **span,
        "kind": "clarify",
        "text": message,
        "actionKey": f"clarify:{start}",
    }


async def _knowledge_card(knowledge, query, category, **options):
    label = category_label(category)
    try:
        rows = await knowledge.retrieve(query, label, cross_category=True, **options)
        fields = ("title", "summary", "category", "sourceId", "passageId")
        items = [
            sanitize_tool_output({key: card[key] for key in fields})
            for card in rows[:2]
            if knowledge.valid(card)
        ]
        simulated = any(card.get("status") == "sample" for card in rows[:2])
    except Exception as exc:
        logger.warning("语音词卡检索降级 %s", type(exc).__name__)
        items, simulated = [], False
    return {
        "query": query,
        "status": "ok" if items else "empty",
        "simulated": simulated,
        "items": items,
    }


def create(
    catalog,
    orch,
    speech,
    preview,
    feedback,
    dist,
    traces=None,
    *,
    media_folder=None,
    media_v3_dir=None,
    media_review_dir=None,
    semantic_preview=None,
    knowledge=None,
    rate_limiter=None,
    telemetry=None,
    ports=None,
):
    active_knowledge = knowledge or (orch.knowledge if orch else None)

    @asynccontextmanager
    async def lifespan(app):
        try:
            async with consume_feedback(ports, telemetry), startup_warmup(
                asr=speech, knowledge=active_knowledge, semantic=semantic_preview
            ):
                yield
        finally:
            if semantic_preview is not None:
                await semantic_preview.aclose()
            if active_knowledge is not None:
                await active_knowledge.aclose()
            if ports is not None:
                await ports.aclose()

    app = FastAPI(lifespan=lifespan)
    catalog_mode = getattr(catalog, "catalog_mode", "legacy")
    v3_root = Path(media_v3_dir).absolute() if media_v3_dir is not None else None
    media = set() if catalog_mode == "v3" else {
        url
        for v in catalog.by_id.values()
        for url in (v.photo, v.recording, v.curve)
        if url
    }
    passages = (
        {(c["sourceId"], c["passageId"]): c for c in orch.knowledge.cards}
        if orch
        else {}
    )

    def valid_origin(req):
        method = getattr(req, "method", "WEBSOCKET")
        scheme = getattr(getattr(req, "url", None), "scheme", "ws")
        return validate_request(req.headers, method=method, scheme=scheme)

    if media_review_dir is not None:
        from .media_review_local import install_media_review

        install_media_review(app, media_review_dir, valid_origin)

    install_http_middleware(
        app,
        media_review_dir=media_review_dir,
        rate_limiter=rate_limiter,
    )
    install_ops_routes(
        app,
        catalog=catalog,
        catalog_mode=catalog_mode,
        telemetry=telemetry,
    )

    # Starlette 在用户中间件外生成未处理异常的 500 响应，保留其默认正文。
    @app.exception_handler(500)
    async def server_error(request, exc):
        return PlainTextResponse(
            "Internal Server Error", 500, headers={"Cache-Control": cache_control_for(request.url.path, 500)}
        )

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse({"detail": str(exc)}, 422)

    @app.get("/api/v1/features")
    def features():
        return dict(
            catalogMode=catalog_mode,
            mediaReview=media_review_dir is not None,
            simulatedCatalog=catalog_mode != "v3" and (
                media_folder is None or any(v.simulated for v in catalog.by_id.values())
            ),
            catalogRevision=catalog.revision,
            agent=bool(orch),
            voice=bool(speech),
            voiceMode=speech.provider.mode if speech else None,
            voiceModel=speech.provider.model if speech else None,
            voiceLog=bool(traces),
            semanticPreview=bool(semantic_preview and semantic_preview.enabled),
        )

    @app.api_route("/api/v1/media/v3/{kind}/{name}", methods=["GET", "HEAD"])
    def get_v3_media(kind: str, name: str):
        from backend.experimental_v3.media_manifest import validate_media_name
        from backend.infrastructure.catalog_v3_adapter import is_media_file

        if kind == "clips":
            # 只接受台账同版录音登记的编号，不使用请求中的路径定位原始文件。
            path = getattr(catalog, "clip_paths", {}).get(name)
        elif kind in ("photos", "studio", "audio") and v3_root and validate_media_name(name):
            path = v3_root / kind / name
        else:
            raise HTTPException(404)
        if path is None or not is_media_file(path):
            raise HTTPException(404)
        # 部分 Windows 主机没有注册 WebP，按 V3 文件格式显式返回图片类型。
        media_type = "image/webp" if path.suffix == ".webp" else None
        return FileResponse(path, media_type=media_type, headers={"X-Content-Type-Options": "nosniff"})

    @app.api_route("/api/v1/media/{revision}/{name:path}", methods=["GET", "HEAD"])
    def get_media(revision: str, name: str):
        from backend.infrastructure.store import media_file

        if (
            not media_folder
            or revision != catalog.revision
            or f"/api/v1/media/{revision}/{name}" not in media
        ):
            raise HTTPException(404)
        try:
            path = media_file(media_folder, name)
        except (OSError, ValueError):
            raise HTTPException(404)
        return FileResponse(path, headers={"X-Content-Type-Options": "nosniff"})

    @app.get("/api/v1/knowledge/lookup")
    async def lookup(
        term: Annotated[str, Query(min_length=1, max_length=80)],
        category: Category = "keyboard",
    ):
        if active_knowledge is None:
            return dict(query=term, status="empty", items=[])
        card = await _knowledge_card(active_knowledge, term, category, top_k=2)
        return {key: card[key] for key in ("query", "status", "items")}

    @app.get("/api/v1/knowledge/reference")
    def reference(sourceId: str, passageId: str):
        card = passages.get((sourceId, passageId))
        if not card or not orch.knowledge.valid(card):
            raise HTTPException(404)
        evidence = {k: card[k] for k in ("summary", "claimIds")}
        body = card.get("body")
        if isinstance(body, str) and body.strip():
            evidence["body"] = body
        return sanitize_tool_output(evidence)

    @app.post("/api/v1/catalog/browse")
    async def browse(r: Browse):
        rows = await asyncio.to_thread(catalog.browse, r.category, r.criteria, r.page, r.query)
        result = r.envelope() | rows
        await attach_options(catalog, r, r.criteria, result)
        return result

    def rule_snapshot(r):
        if semantic_preview is not None:
            return semantic_preview.preview_sync(
                r.transcript, r.criteria, r.category, r.locked
            )
        c, hint = preview(r.transcript, r.criteria, r.category, r.locked)
        return PreviewSnapshot(
            criteria=c, hint=hint, highlights=[], semanticPending=False
        )

    def record_preview(r, result):
        if traces and r.voiceTraceId and (trace := traces.lookup(r)):
            trace.preview(r, result)

    def preview_page(r):
        snapshot = rule_snapshot(r)
        result = (
            r.envelope()
            | catalog.browse(r.category, snapshot.criteria, r.page, r.query)
            | {
                "criteria": asdict(snapshot.criteria),
                "hint": snapshot.hint,
                "highlights": snapshot.highlights,
            }
        )
        return snapshot.criteria, result

    @app.post("/api/v1/catalog/preview")
    async def fast(r: Preview):
        criteria, result = await asyncio.to_thread(preview_page, r)
        await attach_options(catalog, r, criteria, result)
        record_preview(r, result)
        return result

    @app.post("/api/v1/catalog/preview/stream")
    async def preview_stream(r: Preview):
        async def offline():
            yield rule_snapshot(r)

        async def events():
            previous = result = None
            cards = {}
            actions = {}
            if semantic_preview is not None:
                kwargs = dict(
                    is_final=r.isFinal,
                    confirmed=r.confirmedCriteria,
                    command_offset=r.commandOffset,
                    knowledge_offset=r.knowledgeOffset,
                )
                if "session_key" in inspect.signature(semantic_preview.stream_preview).parameters:
                    kwargs["session_key"] = r.voiceTraceId or r.requestId
                snapshots = semantic_preview.stream_preview(
                    r.transcript,
                    r.criteria,
                    r.category,
                    r.locked,
                    **kwargs,
                )
            else:
                snapshots = offline()
            async with aclosing(snapshots):
                async for snapshot in snapshots:
                    # 只更新词卡、提示、高亮或等待状态时，沿用同一请求的上次查询。
                    if previous is None or snapshot.criteria != previous:
                        previous = snapshot.criteria
                        args = (r.category, previous, r.page, r.query)
                        if catalog_mode == "v3":
                            # SQLite 和全库排序移出事件循环，避免阻塞其他预览流。
                            rows = await asyncio.to_thread(catalog.browse, *args)
                        else:
                            rows = catalog.browse(*args)
                        page = r.envelope() | rows
                    result = page | asdict(snapshot)
                    command = result.pop("voiceCommand")
                    if command:
                        signature = json.dumps(
                            (command, result["criteria"], r.compareIds)
                        )
                        if signature not in actions:
                            actions[signature] = _voice_action(
                                catalog, command, page["items"], snapshot.criteria, r
                            )
                        result["voiceAction"] = actions[signature]
                    query = result.pop("knowledgeQuery")
                    span = result.pop("knowledgeSpan")
                    if query and active_knowledge is not None:
                        key = knowledge_query_key(query)
                        if key not in cards:
                            cards[key] = await _knowledge_card(
                                active_knowledge, query, r.category
                            )
                        card = cards[key]
                        # 区间属于本次提问，不随检索结果缓存。旧协议空卡保持原有形状。
                        if span is None and card["status"] == "ok":
                            span = locate_knowledge_span(r.transcript, query)
                        if span:
                            card = card | {"spanStart": span[0], "spanEnd": span[1]}
                        result["knowledgeCard"] = card
                    if r.isFinal and not snapshot.semanticPending:
                        await attach_options(catalog, r, snapshot.criteria, result)
                    data = json.dumps(result, ensure_ascii=False)
                    yield f"event: snapshot\ndata: {data}\n\n"
            if result is not None:
                record_preview(r, result)
            yield "event: done\ndata: {}\n\n"

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no"},
        )

    @app.post("/api/v1/catalog/versions")
    def versions(r: Versions):
        if (
            len(set(r.versionIds)) != len(r.versionIds)
            or r.compare
            and len(r.versionIds) != 2
        ):
            raise ValueError("编号错误")
        return r.envelope() | catalog.get_versions(r.versionIds, r.criteria)

    @app.post("/api/v1/feedback")
    def report(r: Feedback, tasks: BackgroundTasks):
        if r.versionId not in catalog.by_id:
            raise HTTPException(403)
        result = feedback(r.submissionId, r.versionId, r.kind, r.detail)
        if ports is not None:
            tasks.add_task(enqueue_feedback, ports.queue, r, catalog.revision)
        return r.envelope() | result

    @app.post("/api/v1/voice/ticket")
    async def ticket(r: Meta):
        if not speech:
            raise HTTPException(503)
        return r.envelope() | speech.ticket()

    @app.websocket("/api/v1/voice/stream")
    async def stream(ws: WebSocket):
        if not speech or not valid_origin(ws):
            return await ws.close(1008)
        try:
            await speech.stream(ws)
        except Exception:
            # 浏览器发送 cancel 后可能先于服务端关闭连接，不能重复发关闭帧。
            if ws.client_state.name == ws.application_state.name == "CONNECTED":
                with suppress(WebSocketDisconnect):
                    await ws.close(1011)

    @app.post("/api/v1/ag-ui/runs/{turn}/cancel")
    async def cancel(turn: str, r: Cancel):
        if orch:
            orch.cancel(r, turn)
        return r.envelope() | {"status": "ok"}

    @app.post("/api/v1/ag-ui/run")
    async def submit(r: Turn):
        if not orch:
            raise HTTPException(503)
        run = orch.start(r)
        if run.request is r and traces and (trace := traces.lookup(r)):
            run.task.add_done_callback(lambda _: trace.completed(run))

        async def events():
            pos = r.cursor
            while True:
                run.signal.clear()
                while pos < len(run.events) and not run.guard.cancelled:
                    event = run.events[pos]
                    if event.get("name") == "evidence.refs" and not all(
                        orch.knowledge.valid(c) for c in event["value"]["refs"]
                    ):
                        event = {
                            "type": "CUSTOM",
                            "name": "evidence.refs",
                            "value": {"refs": []},
                        }
                    pos += 1
                    yield f"id: {pos}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
                if run.finished:
                    break
                try:
                    await asyncio.wait_for(run.signal.wait(), 10)
                except TimeoutError:
                    yield ": ping\n\n"

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no"},
        )

    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True))
    return app
