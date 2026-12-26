"""只有 Fetch 接触视频平台。派生线程跨两遍独立消费 ASR 通知。"""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from queue import Queue
import random
import tempfile
import time

from .asr import Transcriber
from .catalog import build_queries
from .derived import DerivedWorker
from .download import AudioCorruptError, Downloader
from .matcher import Matcher, classify
from .ocr import OcrEngine, needs_ocr
from .providers.base import CookieExpiredError, RiskControlError, SearchParseError
from .report import export_snapshots
from .schemas import Candidate, ErrorCode, IssueRecord, RawMeta, RETRYABLE, archive_fields
from .state import atomic_json
from .variants import VariantExtractor


class CircuitBreaker:
    def __init__(self, threshold=3):
        self.threshold = threshold
        self.streak = 0

    @property
    def is_open(self):
        return self.streak >= self.threshold

    def risk(self):
        self.streak += 1

    def success(self):
        self.streak = 0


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

    def _issue(self, pid, platform, stage, code, detail="", query="", candidate=None):
        issue = IssueRecord(pid, platform, stage, code, self.pass_no, str(detail),
                            candidate.matched_query if candidate else query,
                            candidate.url if candidate else "", candidate.source_id if candidate else "")
        self.state.record(issue)
        if stage == "ocr" and candidate:
            self.state.mark_status(candidate.key, ocr="needs_video" if code in RETRYABLE else "failed")
        if code in RETRYABLE and issue.query and stage != "ocr":
            self.runner.retries[pid, platform].add(issue.query)

    def _pace(self, platform):
        if platform in self.last_request:
            self.runner.sleep(random.uniform(*self.config.delays[platform]))
        self.last_request.add(platform)

    def _call(self, pid, platform, stage, func, *, query="", candidate=None):
        breaker = self.breakers[platform]
        if platform in self.runner.expired:
            self._issue(pid, platform, stage, ErrorCode.COOKIE, query=query, candidate=candidate)
            return None
        if breaker.is_open:
            self._issue(pid, platform, stage, ErrorCode.CIRCUIT, query=query, candidate=candidate)
            return None
        self._pace(platform)
        try:
            result = func()
        except Exception as exc:
            code = _error(exc, stage)
            if code == ErrorCode.RISK:
                breaker.risk()
            else:
                breaker.success()
            if code == ErrorCode.COOKIE:
                self.runner.expired.add(platform)
            if code == ErrorCode.AUDIO:
                self.runner.corrupt.add(candidate.key)
            self._issue(pid, platform, stage, code, exc, query, candidate)
            if stage == "enrich" and code in (ErrorCode.PARSE, ErrorCode.TIMEOUT):
                return getattr(exc, "partial", None) or candidate
            return None
        breaker.success()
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
            try:
                if hit.platform != platform:
                    raise SearchParseError("候选来源和平台不一致")
                hit = replace(hit, matched_query=query)
                match = self.runner.matcher.match(product, hit)
                if not match and self.runner.matcher.brand_roundup(product, hit):
                    # 品牌横评往往只在章节或详情列型号。没有独立证据仍然拒绝。
                    detail = self._enrich(pid, hit)
                    if not detail:
                        if self.breakers[platform].is_open or platform in self.runner.expired:
                            break
                        continue
                    match = self.runner.matcher.match(product, detail)
                if not match or self.state.has_title(pid, match.title):
                    continue
                gaps = self.state.deficits(pid)
                # 搜索卡缺标签时“声音”可能暂归评测，给详情一次补充打字音证据的机会。
                if not gaps[match.video_type] and not (
                        gaps["typing"] and classify(match.title, [*match.tags, "打字音"]) == "typing"):
                    continue
                if match.is_compilation:
                    # 两遍所有平台的单品均优先于任何合集。
                    self.runner.compilations[platform][match.key][pid] = self.runner.with_hints(match)
                else:
                    self._collect(match, [pid], deferred)
            except Exception as exc:
                self._issue(pid, platform, "search", ErrorCode.PARSE, exc, query)
            if self.breakers[platform].is_open or platform in self.runner.expired:
                break

    def _product(self, product):
        pid = product.product_id
        queries = build_queries(product, self.pass_no)
        for platform in self.config.platforms:
            if platform not in self.providers or platform in self.runner.expired:
                continue
            retries = sorted(self.runner.retries.pop((pid, platform), ()))
            deferred = {}
            work = [(q, None) for q in retries]
            work.extend((q, k) for k, values in queries.items() for q in values if q not in retries)
            for query, bucket in work:
                gaps = self.state.deficits(pid)
                if not any(gaps.values()):
                    return
                if bucket and not gaps[bucket]:
                    continue
                if self.breakers[platform].is_open:
                    self._issue(pid, platform, "search", ErrorCode.CIRCUIT, query=query)
                    break
                try:
                    self._search(product, platform, query, bucket is None, deferred)
                except Exception as exc:
                    self._issue(pid, platform, "search", _error(exc, "search"), exc, query)
                if platform in self.runner.expired:
                    break
            # 同一遍、同一平台的所有词均已尝试，再用相同轴或未标轴的单品补足。
            for candidate in deferred.values():
                if (not self.state.deficits(pid)["typing"] or self.breakers[platform].is_open
                        or platform in self.runner.expired):
                    break
                try:
                    self._collect(candidate, [pid])
                except Exception as exc:
                    self._issue(pid, platform, "download", _error(exc, "download"), exc, candidate=candidate)

    def _novel(self, pid, candidate):
        return bool(set(candidate.switch_hints) - self.state.typing_switches(pid))

    def _collect(self, candidate, ids, deferred=None):
        key, platform = candidate.key, candidate.platform
        ids = [pid for pid in ids if not self.state.has_title(pid, candidate.title)]
        if not ids or key in self.runner.corrupt or key in self.runner.out_of_range:
            return
        if self.state.fetched(key):
            if candidate.is_compilation:
                changed = False
                for pid in ids:
                    changed |= self.state.link(key, pid)
                row = self.state.asset(key)
                if changed and row["ocr_status"] == "pending":
                    self._schedule(RawMeta.from_json(row["meta_json"]), candidate)
            return
        if key in self.attempted or platform in self.runner.expired:
            return
        if deferred is not None and key in deferred:
            return
        enriched = self._enrich(ids[0], candidate)
        if not enriched:
            self.attempted.add(key)
            return
        enriched = self.runner.with_hints(enriched)
        # 详情标签可能补全试听证据，复核时同时更新分桶和对应缺额。
        matches = {pid: match for pid in ids
                   if (match := self.runner.matcher.match(self.runner.by_id[pid], enriched))
                   and self.state.deficits(pid)[match.video_type]
                   and not self.state.has_title(pid, match.title)}
        if not matches:
            return
        ids = list(matches)
        enriched = matches[ids[0]]
        if deferred is not None and enriched.video_type == "typing" and not self._novel(ids[0], enriched):
            deferred[key] = enriched
            return
        self.attempted.add(key)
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
        self.state.add(meta)
        self._schedule(meta, enriched)

    def _schedule(self, meta, candidate):
        directory = self.config.asset_dir(*meta.key)
        if self.media is not None:
            self.media.put((meta.key, candidate))
        else:
            cc = directory / (meta.subtitle.file or "native.srt")
            text = cc.read_text("utf-8-sig") if cc.exists() else ""
            if needs_ocr(meta, [self.runner.by_id[i] for i in meta.product_ids], text):
                self._video(VideoRequest(meta.key, candidate))

    def _fill_compilations(self):
        for platform in self.config.platforms:
            for prefer_new in (True, False):
                for matches in self.runner.compilations[platform].values():
                    ids = [pid for pid, c in matches.items() if self.state.deficits(pid)[c.video_type]
                           and (not prefer_new or c.video_type != "typing" or self._novel(pid, c))]
                    if ids:
                        try:
                            self._collect(matches[ids[0]], ids)
                        except Exception as exc:
                            self._issue(ids[0], platform, "download", _error(exc, "download"), exc,
                                        candidate=matches[ids[0]])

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
            with _providers(self.config, self.runner.providers) as self.providers:
                while True:
                    job = self.jobs.get()
                    if job is None:
                        break
                    if job is _DRAIN:
                        if self.pass_no == 2:
                            self._fill_compilations()
                        if self.media is None:
                            break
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
                if self.runner.derived is not None:
                    self.runner.derived.notify(key)
            if row["ocr_status"] != "pending":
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
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="intake") as pool:
            tasks = []
            if media is not None:
                tasks.append(pool.submit(GpuWorker(self, pass_no, jobs, media).run))
            if jobs is not None:
                tasks.append(pool.submit(FetchWorker(self, pass_no, jobs, media).run,
                                         self.state.under_quota(products)))
            for task in tasks:
                task.result()

    def run(self, products, stage="all", retry_issues=False, *, with_derived=False,
            derive_only="all", force_derived=False, llm_max_calls=None, llm_budget_cny=None):
        if stage not in ("all", "fetch", "gpu", "derive"):
            raise ValueError(stage)
        if with_derived and stage not in ("all", "gpu"):
            raise ValueError("--with-derived 仅用于 all 或 gpu")
        if derive_only not in ("all", "clips", "specs"):
            raise ValueError(derive_only)
        self.derived = None
        self.expired, self.corrupt, self.out_of_range = set(), set(), set()
        self.searched = set()
        self.retries = defaultdict(set)
        self.compilations = defaultdict(lambda: defaultdict(dict))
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
        if stage == "derive" or with_derived:
            self.derived = DerivedWorker(self.state, self.by_id, products, only=derive_only,
                                         force=force_derived, max_calls=llm_max_calls,
                                         budget_cny=llm_budget_cny, standalone=stage == "derive")
            if stage == "derive":
                self.derived.run()
                return {"derived": self.derived.result()}
            try:
                self.derived.start()
            except RuntimeError:
                self.derived.failures += 1
        try:
            coverage = self._collect(products, stage)
        finally:
            if self.derived is not None and self.derived.ident is not None:
                self.derived.ready.put(None)
                self.derived.join()
        if self.derived is not None:
            coverage["derived"] = self.derived.result()
        return coverage

    def _collect(self, products, stage):
        ids = [p.product_id for p in products]
        run_id = self.state.start_run(stage, ids)
        self._pass(products, stage, 1)
        passes = 1
        if stage != "gpu" and (self.state.under_quota(products) or self.state.pending(ids, video=True)
                               or (stage == "all" and self.state.pending(ids))):
            self.sleep(self.config.cooldown)
            self._pass(products, stage, 2)
            passes += 1
        self.state.finish_run(run_id, passes)
        return export_snapshots(self.state, self.catalog)
