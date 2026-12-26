"""Fetch 串行搜源和补画面，独立线程池下载校验音轨。派生线程跨两遍消费 ASR 通知。"""
from collections import Counter, defaultdict
from concurrent.futures import ALL_COMPLETED, FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import contextmanager
from dataclasses import dataclass, replace
import json
from pathlib import Path
from queue import Queue
import random
import tempfile
from threading import Lock
import time

from .asr import Transcriber
from .catalog import build_queries
from .derived import DerivedWorker
from .download import AudioCorruptError, Downloader
from .matcher import Matcher, classify, normalize
from .ocr import OcrEngine, needs_ocr, needs_switch_ocr
from .providers.base import CookieExpiredError, RiskControlError, SearchParseError
from .report import export_snapshots
from .schemas import Candidate, ErrorCode, IssueRecord, RawMeta, RETRYABLE, archive_fields, public_title
from .state import atomic_json
from .variants import VariantExtractor


class CircuitBreaker:
    def __init__(self, threshold=3):
        self.threshold = threshold
        self._streaks = Counter()
        self._lock = Lock()

    @property
    def streak(self):
        with self._lock:
            return self._streaks.total()

    @property
    def is_open(self):
        return self.streak >= self.threshold

    def risk(self, source="api"):
        with self._lock:
            self._streaks[source] += 1

    def success(self, source="api"):
        # 详情成功不能掩盖连续的下载风控，迟到的成功也不能解除本遍熔断。
        with self._lock:
            if self._streaks.total() < self.threshold:
                self._streaks[source] = 0


def _error(exc, stage):
    for exc_type, code in ((RiskControlError, ErrorCode.RISK), (CookieExpiredError, ErrorCode.COOKIE),
                           (AudioCorruptError, ErrorCode.AUDIO), (SearchParseError, ErrorCode.PARSE),
                           ((TimeoutError, ConnectionError), ErrorCode.TIMEOUT)):
        if isinstance(exc, exc_type):
            return code
    return {"download": ErrorCode.DOWNLOAD, "ocr": ErrorCode.OCR}.get(stage, ErrorCode.PARSE)


@contextmanager
def _providers(config, injected):
    if injected is not None:
        yield injected
        return
    from .browser import BrowserSession
    from .providers.bilibili import BilibiliProvider
    from .providers.douyin import DouyinProvider
    from .providers.xiaohongshu import XiaohongshuProvider

    with BrowserSession(config) as session:
        adapters = [cls(session) for cls in (BilibiliProvider, DouyinProvider, XiaohongshuProvider)
                    if cls.platform in config.platforms]
        yield {p.platform: p for p in adapters}


@dataclass
class VideoRequest:
    key: tuple[str, str]
    candidate: Candidate | None


# 搜源结束后，GPU 把最后一批画面请求送回原线程，再通知 Fetch 可以退出。
_DRAIN = object()


class FetchWorker:
    def __init__(self, runner, pass_no, jobs, media):
        self.runner, self.state, self.config = runner, runner.state, runner.config
        self.pass_no, self.jobs, self.media = pass_no, jobs, media
        self.breakers = {p: CircuitBreaker(self.config.risk_threshold) for p in self.config.platforms}
        self.attempted = set()
        self.last_request = set()
        self.details = {}
        # 只有 Fetch 提交并回收 future。共享状态与 SQLite 共用可重入锁，
        # 确保一个来源从预留转为已入库时既不漏计也不重复计数。
        self.pending = set()
        self.lock = self.state.lock
        self.in_flight: dict[tuple[str, str], tuple[Candidate, list[str]]] = {}
        self.shared_media: dict[tuple[str, str], Candidate] = {}

    def _reserved(self, pid):
        return (hit for hit, ids in self.in_flight.values() if pid in ids)

    def _deficits(self, pid):
        with self.lock:
            return self.state.deficits(pid, reserved=(hit.video_type for hit in self._reserved(pid)))

    def _has_title(self, pid, title):
        normalized = normalize(public_title(title))
        with self.lock:
            return (any(normalize(hit.title) == normalized for hit in self._reserved(pid))
                    or self.state.has_title(pid, title))

    def _novel(self, pid, candidate):
        with self.lock:
            switches = self.state.typing_switches(pid)
            for hit in self._reserved(pid):
                if hit.video_type == "typing":
                    switches.update(hit.switch_hints)
            return bool(set(candidate.switch_hints) - switches)

    def _blocked(self, platform):
        with self.lock:
            if platform in self.runner.expired:
                return ErrorCode.COOKIE
            if self.breakers[platform].is_open:
                return ErrorCode.CIRCUIT

    def _issue(self, pid, platform, stage, code, detail="", query="", candidate=None):
        issue = IssueRecord(pid, platform, stage, code, self.pass_no, str(detail),
                            candidate.matched_query if candidate else query,
                            candidate.url if candidate else "", candidate.source_id if candidate else "")
        self.state.record(issue)
        if stage == "ocr" and candidate:
            self.state.mark_status(candidate.key, ocr="needs_video" if code in RETRYABLE else "failed")
        if code in RETRYABLE and issue.query and stage != "ocr":
            with self.lock:
                self.runner.retries[pid, platform].add(issue.query)

    def _pace(self, platform):
        if platform in self.last_request:
            self.runner.sleep(random.uniform(*self.config.delays[platform]))
        self.last_request.add(platform)

    def _call(self, pid, platform, stage, func, *, query="", candidate=None):
        breaker = self.breakers[platform]
        source = "download" if stage == "download" else "api"
        if stage != "download" and not self._blocked(platform):
            self._pace(platform)
        # 在排队或限速等待期间，其他请求可能已触发熔断或登录失效。
        blocked = self._blocked(platform)
        if blocked:
            self._issue(pid, platform, stage, blocked, query=query, candidate=candidate)
            return None
        try:
            result = func()
            if stage == "download" and result is None:
                raise RuntimeError("下载器未返回音轨")
        except Exception as exc:
            code = _error(exc, stage)
            with self.lock:
                if code == ErrorCode.RISK:
                    breaker.risk(source)
                else:
                    breaker.success(source)
                if code == ErrorCode.COOKIE:
                    self.runner.expired.add(platform)
                if code == ErrorCode.AUDIO:
                    self.runner.corrupt.add(candidate.key)
            self._issue(pid, platform, stage, code, exc, query, candidate)
            if stage == "enrich" and code in (ErrorCode.PARSE, ErrorCode.TIMEOUT):
                return getattr(exc, "partial", None) or candidate
            return None
        breaker.success(source)
        return result

    def _enrich(self, pid, candidate):
        platform, key = candidate.platform, candidate.key
        provider = self.providers[platform]
        if getattr(provider, "enrich_is_local", False):
            return provider.enrich(candidate)
        if key not in self.details:
            detail = self._call(pid, platform, "enrich", lambda: provider.enrich(candidate),
                                candidate=candidate)
            if detail is None:
                return None
            if detail.key != key:
                raise SearchParseError("详情来源与搜索卡不一致")
            self.details[key] = detail
        return replace(self.details[key], video_type=candidate.video_type,
                       is_compilation=candidate.is_compilation, matched_query=candidate.matched_query)

    def _search(self, product, platform, query, retry, deferred):
        pid = product.product_id
        provider = self.providers[platform]
        # 直链随会话过期，抖音与小红书每次从响应取得最新凭据。
        # 仅在同一批内复用 B 站公共卡片，后续批次允许缺额款发现新视频。
        cached = platform == "bilibili" and not retry and query in self.runner.searched
        hits = self.state.cached(platform, query) if cached else None
        if hits is None:
            hits = self._call(pid, platform, "search", lambda: provider.search(query), query=query)
            if hits is None:
                return
            self.state.cache(platform, query, hits)
            if platform == "bilibili":
                self.runner.searched.add(query)
        if not hits:
            self._issue(pid, platform, "search", ErrorCode.ZERO, query=query)
        for hit in hits:
            gaps = self._deficits(pid)
            if not any(gaps.values()) or self._blocked(platform):
                break
            try:
                if hit.platform != platform:
                    raise SearchParseError("候选来源和平台不一致")
                hit = replace(hit, matched_query=query)
                # 品牌横评也可能要先查详情。满桶时只保留可由详情补判为试听的“声音”卡。
                if not gaps[classify(hit.title, hit.tags)] and not (
                        gaps["typing"] and classify(hit.title, [*hit.tags, "打字音"]) == "typing"):
                    continue
                match = self.runner.matcher.match(product, hit)
                if not match:
                    # 品牌横评往往只在章节或详情列型号。没有独立证据仍然拒绝。
                    if not self.runner.matcher.brand_roundup(product, hit) or self._has_title(pid, hit.title):
                        continue
                    detail = self._enrich(pid, hit)
                    if not detail:
                        continue
                    match = self.runner.matcher.match(product, detail)
                    if not match:
                        continue
                if match.is_compilation:
                    # 两遍所有平台的单品均优先于任何合集。
                    if not self._has_title(pid, match.title):
                        self.runner.compilations[platform][match.key][pid] = self.runner.with_hints(match)
                else:
                    self._collect(match, [pid], deferred)
            except Exception as exc:
                self._issue(pid, platform, "search", ErrorCode.PARSE, exc, query)

    def _product(self, product):
        pid = product.product_id
        queries = build_queries(product, self.pass_no)
        for platform in self.config.platforms:
            if platform not in self.providers or self._blocked(platform) == ErrorCode.COOKIE:
                continue
            with self.lock:
                retries = sorted(self.runner.retries.pop((pid, platform), ()))
            deferred = {}
            work = [(q, None) for q in retries]
            work.extend((q, k) for k, values in queries.items() for q in values if q not in retries)
            for query, bucket in work:
                gaps = self._deficits(pid)
                if not any(gaps.values()):
                    return
                if bucket and not gaps[bucket]:
                    continue
                blocked = self._blocked(platform)
                if blocked:
                    if blocked == ErrorCode.CIRCUIT:
                        self._issue(pid, platform, "search", blocked, query=query)
                    break
                try:
                    self._search(product, platform, query, bucket is None, deferred)
                except Exception as exc:
                    self._issue(pid, platform, "search", _error(exc, "search"), exc, query)
            # 同一遍、同一平台的所有词均已尝试，再用相同轴或未标轴的单品补足。
            for candidate in deferred.values():
                if not self._deficits(pid)["typing"] or self._blocked(platform):
                    break
                try:
                    self._collect(candidate, [pid])
                except Exception as exc:
                    self._issue(pid, platform, "download", _error(exc, "download"), exc, candidate=candidate)

    def _collect(self, candidate, ids, deferred=None):
        key, platform = candidate.key, candidate.platform
        with self.lock:
            if key in self.runner.corrupt or key in self.runner.out_of_range:
                return
        if self.state.fetched(key):
            if candidate.is_compilation:
                meta = RawMeta.from_json(self.state.asset(key)["meta_json"])
                changed = False
                for pid in ids:
                    with self.lock:
                        if self._deficits(pid)[meta.video_type] and not self._has_title(pid, meta.title):
                            changed |= self.state.link(key, pid)
                row = self.state.asset(key)
                if changed and row["ocr_status"] == "pending":
                    self._schedule(RawMeta.from_json(row["meta_json"]), candidate)
            return
        if key in self.attempted or self._blocked(platform):
            return
        if deferred is not None and key in deferred:
            return
        ids = [pid for pid in ids if not self._has_title(pid, candidate.title)]
        if not ids:
            return
        enriched = self._enrich(ids[0], candidate)
        if not enriched:
            self.attempted.add(key)
            return
        enriched = self.runner.with_hints(enriched)
        # 详情标签可能补全试听证据，复核时同时更新分桶和对应缺额。
        matches = {pid: match for pid in ids
                   if (match := self.runner.matcher.match(self.runner.by_id[pid], enriched))}
        with self.lock:
            ids = [pid for pid, match in matches.items() if self._deficits(pid)[match.video_type]
                   and not self._has_title(pid, match.title)]
            if not ids or self._blocked(platform):
                return
            enriched = matches[ids[0]]
            if deferred is not None and enriched.video_type == "typing" and not self._novel(ids[0], enriched):
                deferred[key] = enriched
                return
            self.in_flight[key] = (enriched, ids)
        try:
            self.pending.add(self.download_pool.submit(self._download, enriched, ids))
        except Exception as exc:
            with self.lock:
                del self.in_flight[key]
            self._issue(ids[0], platform, "download", ErrorCode.DOWNLOAD, exc, candidate=enriched)
            return
        self.attempted.add(key)
        if len(self.pending) >= 2 * self.config.download_workers:
            self._wait_downloads(FIRST_COMPLETED)

    def _wait_downloads(self, until=ALL_COMPLETED):
        done, self.pending = wait(self.pending, return_when=until)
        for future in done:
            future.result()

    def _download(self, candidate, ids):
        try:
            meta = self._fetch_audio(candidate, ids)
            with self.lock:
                if meta:
                    self.state.add(meta)
                del self.in_flight[candidate.key]
            if meta:
                self._schedule(meta, candidate)
        except Exception as exc:
            with self.lock:
                self.in_flight.pop(candidate.key, None)
            self._issue(ids[0], candidate.platform, "download", _error(exc, "download"),
                        exc, candidate=candidate)

    def _fetch_audio(self, enriched, ids):
        key, platform = enriched.key, enriched.platform
        directory = self.config.asset_dir(*key)
        self.config.runtime_dir.mkdir(parents=True, exist_ok=True)
        # 搜索卡常缺少时长，按完整解码结果复核后再发布，短片不占配额或进入转写。
        with tempfile.TemporaryDirectory(dir=self.config.runtime_dir) as tmp:
            work = Path(tmp)
            audio = self._call(ids[0], platform, "download",
                               lambda: self.runner.downloader.fetch(enriched, work), candidate=enriched)
            if not audio:
                return
            low, high = self.config.durations[enriched.video_type]
            if not low <= audio.duration_sec <= high:
                with self.lock:
                    self.runner.out_of_range.add(key)
                return
            directory.mkdir(parents=True, exist_ok=True)
            (work / audio.file).replace(directory / audio.file)
            native = directory / "native.srt"
            if (work / native.name).is_file():
                (work / native.name).replace(native)
            else:
                native.unlink(missing_ok=True)
        meta = RawMeta.collected(enriched, ids[0], audio, self.pass_no)
        meta.product_ids = sorted(ids)
        return meta

    def _schedule(self, meta, candidate):
        # 不同商品对同一合集的轴体偏好可能不同，等两轮关联结束再做一次 OCR 判定。
        if meta.is_compilation and len(self.runner.compilations[meta.platform].get(meta.key, ())) > 1:
            with self.lock:
                self.shared_media[meta.key] = candidate
            return
        self._enqueue(meta, candidate)

    def _enqueue(self, meta, candidate):
        directory = self.config.asset_dir(*meta.key)
        if self.media is not None:
            self.media.put((meta.key, candidate))
        else:
            cc = directory / (meta.subtitle.file or "native.srt")
            text = cc.read_text("utf-8-sig") if cc.exists() else ""
            if needs_ocr(meta, [self.runner.by_id[i] for i in meta.product_ids], text):
                self.jobs.put(VideoRequest(meta.key, candidate))

    def _fill_compilations(self):
        for platform in self.config.platforms:
            for prefer_new in (True, False):
                for matches in self.runner.compilations[platform].values():
                    ids = [pid for pid, c in matches.items() if self._deficits(pid)[c.video_type]
                           and (not prefer_new or c.video_type != "typing" or self._novel(pid, c))]
                    if ids:
                        try:
                            self._collect(matches[ids[0]], ids)
                        except Exception as exc:
                            self._issue(ids[0], platform, "download", _error(exc, "download"), exc,
                                        candidate=matches[ids[0]])
                # 新轴优先轮结束后，同一合集可直接给其余仍缺额的商品追加关联。
                self._wait_downloads()
            for key, candidate in self.shared_media.items():
                meta = RawMeta.from_json(self.state.asset(key)["meta_json"])
                try:
                    self._enqueue(meta, candidate)
                except Exception as exc:
                    self._issue(meta.product_ids[0], platform, "ocr", ErrorCode.OCR, exc, candidate=candidate)
            self.shared_media.clear()

    def _video(self, request):
        key = request.key
        meta = RawMeta.from_json(self.state.asset(key)["meta_json"])
        candidate = request.candidate or Candidate(meta.platform, meta.source_id, meta.url, meta.title)
        directory = self.config.asset_dir(*key)
        path = self._call(meta.product_ids[0], meta.platform, "ocr",
                          lambda: self.runner.downloader.fetch_video(candidate, directory),
                          candidate=candidate)
        if path:
            if not (directory / "ocr.mp4").is_file():
                raise FileNotFoundError("缺少低清画面")
            self.state.mark_status(key, ocr="pending")
            if self.media is not None:
                self.media.put((key, None))

    def run(self, products):
        remaining = iter(products)
        self.jobs.put(next(remaining, _DRAIN))
        try:
            with (_providers(self.config, self.runner.providers) as self.providers,
                  ThreadPoolExecutor(max_workers=self.config.download_workers,
                                     thread_name_prefix="intake-download") as self.download_pool):
                while True:
                    job = self.jobs.get()
                    if job is None:
                        break
                    if job is _DRAIN:
                        self._wait_downloads()
                        if self.pass_no == 2:
                            self._fill_compilations()
                        if self.media is None:
                            # 下载池已停止投递，最后一批补画面请求排在退出信号前。
                            self.jobs.put(None)
                        else:
                            self.media.put(_DRAIN)
                    elif isinstance(job, VideoRequest):
                        try:
                            self._video(job)
                        except Exception as exc:
                            self.state.mark_status(job.key, ocr="failed")
                            for row in self.state.rows(
                                    "SELECT product_id FROM asset_products WHERE platform=? AND source_id=?",
                                    job.key):
                                self._issue(row[0], job.key[0], "ocr", ErrorCode.OCR, exc)
                    else:
                        try:
                            self._product(job)
                        except Exception as exc:
                            self._issue(job.product_id, self.config.platforms[0], "search", ErrorCode.PARSE, exc)
                        # 每次只投下一款，防止短时有效的画面请求排在全库之后。
                        self.jobs.put(next(remaining, _DRAIN))
        finally:
            if self.media is not None:
                self.media.put(None)


class GpuWorker:
    def __init__(self, runner, pass_no, jobs, media):
        self.runner, self.state = runner, runner.state
        self.pass_no, self.jobs, self.media = pass_no, jobs, media

    def _process(self, key, candidate):
        stage = "asr"
        row = self.state.asset(key)
        try:
            meta = RawMeta.from_json(row["meta_json"])
            directory = self.runner.config.asset_dir(*key)
            products = [self.runner.by_id[pid] for pid in meta.product_ids]
            if row["asr_status"] != "done":
                subtitle, voice = self.runner.transcriber.transcribe(meta, products, directory)
                atomic_json(directory / meta.voice_file, voice.to_dict())
                self.state.update(key, asr="done", subtitle=subtitle)
                meta.subtitle = subtitle
            if row["ocr_status"] != "pending":
                if self.runner.derived is not None:
                    self.runner.derived.notify(key)
                return
            stage = "ocr"
            video = directory / "ocr.mp4"
            text = (directory / "timeline.srt").read_text("utf-8-sig") if meta.subtitle.file else ""
            if needs_ocr(meta, products, text):
                if not video.exists() and self.jobs is not None and key[0] in self.runner.config.platforms:
                    self.jobs.put(VideoRequest(key, candidate))
                    return
                if not video.exists():
                    self.state.mark_status(key, ocr="needs_video")
                    for product in products:
                        self.state.record(IssueRecord(product.product_id, key[0], "ocr", ErrorCode.OCR,
                                                      self.pass_no, "需由 Fetch 阶段补画面", source_id=key[1]))
                    return
                cards = self.runner.ocr.process(meta, products, directory)
                atomic_json(directory / "ocr_cards.json", [card.to_dict() for card in cards])
                self.state.update(key, ocr="done", ocr_file="ocr_cards.json")
            else:
                self.state.update(key, ocr="skipped")
            if self.runner.config.cleanup_video:
                video.unlink(missing_ok=True)
            if self.runner.derived is not None:
                self.runner.derived.notify(key)
        except Exception as exc:
            code = ErrorCode.ASR if stage == "asr" else ErrorCode.OCR
            for link in self.state.rows("SELECT product_id FROM asset_products WHERE platform=? AND source_id=?", key):
                self.state.record(IssueRecord(link[0], key[0], stage, code, self.pass_no,
                                              str(exc), source_id=key[1]))
            self.state.mark_status(key, **{stage: "failed"})

    def run(self):
        try:
            while True:
                item = self.media.get()
                if item is None:
                    break
                if item is _DRAIN:
                    self.jobs.put(None)
                else:
                    self._process(*item)
        finally:
            if self.jobs is not None:
                self.jobs.put(None)


class Runner:
    def __init__(self, state, catalog, *, providers=None, downloader=None,
                 transcriber=None, ocr=None, sleep=time.sleep):
        self.config = state.config
        self.state, self.catalog = state, catalog
        self.derived = None
        self.last_pass_circuit_tripped = False
        self.by_id = {p.product_id: p for p in catalog}
        self.matcher = Matcher(catalog, self.config)
        self.variants = VariantExtractor(catalog)
        self.providers, self.sleep = providers, sleep
        self.downloader = downloader or Downloader(self.config)
        self.transcriber = transcriber or Transcriber(self.config)
        self.ocr = ocr or OcrEngine(self.config)

    def with_hints(self, candidate):
        # 离线复核和在线选择使用相同的公开证据，带参数的来源页只用于当次下载。
        public = Candidate.from_dict(archive_fields(candidate.to_dict()))
        switches, colors = self.variants.extract(public)
        return replace(public, url=candidate.url, switch_hints=switches, color_hints=colors)

    def _pass(self, products, stage, pass_no):
        jobs = Queue() if stage != "gpu" else None
        media = Queue() if stage != "fetch" else None
        ids = [p.product_id for p in products]
        if media is not None:
            for key in self.state.pending(ids):
                media.put((key, None))
            if jobs is None:
                media.put(None)
        if jobs is not None:
            for key in self.state.pending(ids, video=True):
                jobs.put(VideoRequest(key, None))
        fetch = FetchWorker(self, pass_no, jobs, media) if jobs is not None else None
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="intake") as pool:
            tasks = []
            if media is not None:
                tasks.append(pool.submit(GpuWorker(self, pass_no, jobs, media).run))
            if fetch is not None:
                tasks.append(pool.submit(fetch.run, self.state.under_quota(products)))
            for task in tasks:
                task.result()
        self.last_pass_circuit_tripped = fetch is not None and any(b.is_open for b in fetch.breakers.values())

    def _reconcile_switch_ocr(self, products, stage):
        """只消费现有多轴原料，隔离常规搜源、音轨下载和 ASR 队列。"""
        ids = {p.product_id for p in products}
        run_id = self.state.start_run(stage, sorted(ids))
        fetch = FetchWorker(self, 1, None, None)
        gpu = GpuWorker(self, 1, None, None)
        for row in self.state.assets():
            if (row["platform"] not in self.config.platforms or row["fetch_status"] != "done"
                    or row["asr_status"] != "done" or row["ocr_status"] == "done"):
                continue
            meta = RawMeta.from_json(row["meta_json"])
            if not ids.intersection(meta.product_ids) or not needs_switch_ocr(meta):
                continue
            if stage == "fetch":
                if (self.config.asset_dir(*meta.key) / "ocr.mp4").is_file():
                    self.state.mark_status(meta.key, ocr="pending")
                else:
                    self.state.mark_status(meta.key, ocr="needs_video")
                    fetch._video(VideoRequest(meta.key, None))
            elif row["ocr_status"] == "pending":
                gpu._process(meta.key, None)
        self.state.finish_run(run_id, 1)
        return export_snapshots(self.state, self.catalog)

    @property
    def _all_expired(self):
        return self.expired.issuperset(self.config.platforms)

    def run(self, products, stage="all", retry_issues=False, *, batch_size=0, with_derived=False,
            multi_switch_ocr_only=False, derive_only="all", force_derived=False,
            llm_max_calls=None, llm_budget_cny=None):
        if stage not in ("all", "fetch", "gpu", "derive"):
            raise ValueError(stage)
        if type(batch_size) is not int or batch_size < 0:
            raise ValueError("--batch-size 必须是非负整数")
        if batch_size and (multi_switch_ocr_only or stage == "derive"):
            raise ValueError("--batch-size 大于 0 时不可与 --multi-switch-ocr-only 或 --stage derive 同用")
        if with_derived and stage not in ("all", "gpu"):
            raise ValueError("--with-derived 仅用于 all 或 gpu")
        if derive_only not in ("all", "clips", "specs"):
            raise ValueError(derive_only)
        self.derived = None
        self.last_pass_circuit_tripped = False
        self.expired, self.corrupt, self.out_of_range = set(), set(), set()
        self.retries = defaultdict(set)
        if multi_switch_ocr_only:
            if stage not in ("fetch", "gpu") or with_derived or retry_issues:
                raise ValueError("补多轴画面仅支持独立 fetch / gpu")
            return self._reconcile_switch_ocr(products, stage)
        if retry_issues:
            self.corrupt = {(i.platform, i.source_id) for i in self.state.issues()
                            if i.code == ErrorCode.AUDIO}
            issues = [i for i in self.state.issues(retryable=True)
                      if stage == "gpu" or i.platform in self.config.platforms]
            ids = {issue.product_id for issue in issues}
            products = [p for p in products if p.product_id in ids]
            for issue in issues:
                if issue.query:
                    self.retries[issue.product_id, issue.platform].add(issue.query)
        derived_options = {}
        if stage == "derive" or with_derived:
            derived_options = dict(only=derive_only, force=force_derived, max_calls=llm_max_calls,
                                   budget_cny=llm_budget_cny, standalone=stage == "derive")
        if not batch_size:
            return self._run_batch(products, stage, derived_options)
        if not products:
            # 没有可重试商品时，不新增空运行或用空报告覆盖上次进度。
            coverage = export_snapshots(self.state, self.catalog)
            if with_derived:
                coverage["derived"] = DerivedWorker(self.state, self.by_id, [], **derived_options).result()
            return coverage

        starts = range(0, len(products), batch_size)
        before = self.state.rows("SELECT COUNT(*) FROM raw_assets")[0][0]
        reported = self._reported_prefix(products) if with_derived else 0
        for i, start in enumerate(starts, 1):
            end = start + batch_size
            batch = products[start:end]
            if with_derived:
                derived_options["report_products"] = products[:max(end, reported)]
            coverage = self._run_batch(batch, stage, derived_options, batched=True)
            self._progress(i, len(starts), batch, coverage, before)
            before = coverage["fetched_assets"]
            if i == len(starts):
                break
            if self._all_expired:
                print("所选平台登录均已失效，停止后续批次，请重新登录后续跑。", flush=True)
                break
            if self.last_pass_circuit_tripped:
                self.sleep(self.config.cooldown)
        return coverage

    def _reported_prefix(self, products):
        # 同范围续跑时不要让首批缩小上次汇总。只复用编号范围，素材和费用仍从 SQLite 重建。
        path = self.config.derived_dir / "index" / "derived_summary.json"
        try:
            ids = list(json.loads(path.read_text("utf-8"))["products"])
        except (OSError, ValueError, KeyError, TypeError):
            return 0
        return len(ids) if ids == [p.product_id for p in products[:len(ids)]] else 0

    @staticmethod
    def _progress(i, total, batch, coverage, before):
        fetched = coverage["fetched_assets"]
        full = coverage["full"]
        line = (f"第 {i}/{total} 批 {batch[0].product_id}–{batch[-1].product_id}，新增下载 {fetched - before} 条，"
                f"累计下载 {fetched} 条，完成 {coverage['completed_assets']} 条，"
                f"全库覆盖 {full['covered_products']}/{full['total_products']}")
        if "derived" in coverage:
            summary = coverage["derived"]["summary"]
            line += (f"，累计切片 {summary['total_clips']} 段，估算费用 {summary['cost_cny']:.8f} 元"
                     if summary else "，派生汇总未生成")
        print(line, flush=True)

    def _run_batch(self, products, stage, derived_options, *, batched=False):
        self.searched = set()
        self.compilations = defaultdict(lambda: defaultdict(dict))
        if derived_options:
            self.derived = DerivedWorker(self.state, self.by_id, products, previous=self.derived, **derived_options)
            if stage == "derive":
                self.derived.run()
                return {"derived": self.derived.result()}
            try:
                self.derived.start()
            except RuntimeError:
                self.derived.failures += 1
        try:
            coverage = self._collect(products, stage, batched)
        finally:
            if self.derived is not None and self.derived.ident is not None:
                self.derived.ready.put(None)
                self.derived.join()
        if self.derived is not None:
            coverage["derived"] = self.derived.result()
        return coverage

    def _collect(self, products, stage, batched):
        ids = [p.product_id for p in products]
        run_id = self.state.start_run(stage, ids)
        self._pass(products, stage, 1)
        passes = 1
        if (stage != "gpu" and not (batched and self._all_expired)
                and (self.state.under_quota(products) or self.state.pending(ids, video=True)
                     or (stage == "all" and self.state.pending(ids)))):
            self.sleep(self.config.cooldown)
            self._pass(products, stage, 2)
            passes += 1
        self.state.finish_run(run_id, passes)
        return export_snapshots(self.state, self.catalog)
