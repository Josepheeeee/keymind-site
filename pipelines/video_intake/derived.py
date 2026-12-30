"""只消费已经发布的 ASR 结果。原料线程只向无界队列投递键，不等派生任务。"""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from queue import SimpleQueue
from threading import Thread

from .extractor import Extractor
from .report import build_derived_reports
from .slicer import slice_asset


class DerivedWorker(Thread):
    def __init__(self, state, catalog, products, *, only="all", force=False,
                 max_calls=None, budget_cny=None, standalone=False, previous=None, report_products=None):
        super().__init__(name="intake-derived")
        self.state, self.config = state, state.config
        self.catalog = catalog
        self.selected = {p.product_id: p for p in products}
        self.only, self.force = only, force
        self.max_calls, self.budget_cny = max_calls, budget_cny
        self.standalone = standalone
        self.ready = SimpleQueue()
        # 上批线程已退出。仅扫描本批积压，报告、来源去重与模型限额覆盖整次运行。
        self.report_products = self.selected if report_products is None else report_products
        self.seen = previous.seen if previous else set()
        self.extractor = previous.extractor if previous else None
        self.clips = previous.clips if previous else 0
        self.failures = previous.failures if previous else 0
        self.deferred = previous.deferred if previous else 0
        self.summary = {}

    def notify(self, key):
        try:
            self.ready.put(key)
        except Exception:
            # 通知只是加速消费。以 SQLite 为准，退出前会再扫描一次。
            pass

    def _pending(self, key=None):
        # 启动先补历史积压，收尾再检查新关联的合集。两遍采集与重复通知均只消费一次。
        rows = self.state.pending_derived(None if key else self.selected, only=self.only,
                                          force=self.force, key=key)
        for asset in rows:
            # 并发采集时，ASR 落库与画面发布之间也可能触发积压扫描。
            if not self.standalone and asset["ocr_status"] in ("pending", "needs_video"):
                continue
            identity = asset["platform"], asset["source_id"]
            if identity not in self.seen and self.selected.keys() & set(asset["product_ids"]):
                self.seen.add(identity)
                yield identity, asset

    def _assets(self):
        yield from self._pending()
        if not self.standalone:
            for key in iter(self.ready.get, None):
                yield from self._pending(key)
            yield from self._pending()

    def _audio(self, key, asset):
        try:
            clips = slice_asset(self.config, asset)["clips"]
            best = max((item["score"] for item in clips), default=0)
            self.clips += len(clips)
            self.state.record_audio(key, "done" if clips else "no_clip", len(clips), best)
        except Exception:
            self.failures += 1
            self.state.record_audio(key, "failed", error_detail="slice_failed")

    def _specs(self, asset):
        try:
            return self.extractor.extract(self.config, asset, self.catalog)
        except Exception:
            # 三方错误可能含请求头、凭据、响应正文，禁止写入故障表或控制台。
            return {"status": "failed", "error_detail": "extract_failed"}

    def _extract_and_record(self, key, asset):
        # 不按投递顺序等待慢请求。只要已取得用量，就及时保存到 SQLite。
        result = self._specs(asset) if self.extractor else {
            "status": "failed", "error_detail": "invalid_config"}
        status = result["status"]
        if status == "deferred" and asset["specs_status"] in ("done", "skipped_typing", "skipped_short_subtitle"):
            return status  # 限额未放行的强制重跑不改变原有成功状态
        self.state.record_specs(key, status, result.get("model_name", ""),
                                result.get("prompt_tokens", 0), result.get("completion_tokens", 0),
                                result.get("cost_cny", 0), result.get("error_detail", ""))
        return status

    def _count(self, status):
        self.deferred += status == "deferred"
        self.failures += status == "failed"

    def _consume(self):
        # 独立补跑可重叠 FFmpeg 与模型 I/O。限额模式逐条结算，确保顺序可复现。
        parallel = self.standalone and self.max_calls is None and self.budget_cny is None
        pending = {}

        def finish(future):
            key, asset = pending.pop(future)
            self._count(future.result())
            if asset["need_clips"]:
                self._audio(key, asset)

        initialized = self.extractor is not None
        with ThreadPoolExecutor(max_workers=4, thread_name_prefix="specs") as pool:
            for key, asset in self._assets():
                if asset["need_specs"] and not initialized:
                    initialized = True
                    try:
                        self.extractor = Extractor(max_calls=self.max_calls, budget_cny=self.budget_cny)
                    except Exception:
                        self.extractor = None  # 配置错误单独记账，不阻塞本地切片
                # 同一来源先结算规格再切片，确保首轮即可回填。不同来源仍可并发。
                if asset["need_specs"] and parallel:
                    pending[pool.submit(self._extract_and_record, key, asset)] = key, asset
                else:
                    if asset["need_specs"]:
                        self._count(self._extract_and_record(key, asset))
                    if asset["need_clips"]:
                        self._audio(key, asset)
                if len(pending) >= 8:
                    done, _ = wait(pending, return_when=FIRST_COMPLETED)
                    for future in done:
                        finish(future)
            while pending:
                done, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in done:
                    finish(future)

    def run(self):
        try:
            self._consume()
            self.summary = build_derived_reports(self.state, self.report_products)
        except Exception:
            # 即使派生库/报告写入出错，主流水线也照常结束并发布阶段一快照。
            self.failures += 1

    def result(self):
        return {"clips_cut": self.clips, "llm_calls": self.extractor.calls if self.extractor else 0,
                "failures": self.failures, "deferred": self.deferred, "summary": self.summary}
