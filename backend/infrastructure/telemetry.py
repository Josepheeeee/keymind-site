"""本地指标与可选的 OpenTelemetry 追踪。采集路径不配置导出器或发起请求。"""

from collections.abc import Mapping
from contextlib import nullcontext, suppress
from functools import lru_cache

from backend.domain.ports import Labels, TelemetrySink


_COUNTERS = {
    "keymind_harness_reject_total": ("护栏拒绝次数", ("reason",)),
    "keymind_queue_jobs_total": ("后台任务数", ("kind", "status")),
    "keymind_fallback_total": ("降级次数", ("reason",)),
    "keymind_llm_tokens_total": ("模型用量", ("direction",)),
    "keymind_audio_backpressure_total": ("音频队列高水位等待次数", ()),
}
_HISTOGRAMS = {
    "keymind_agent_turn_duration_seconds": ("导购单轮用时（秒）", ("status",)),
    "keymind_tool_duration_seconds": ("工具调用用时（秒）", ("status",)),
    "keymind_preview_duration_seconds": ("语义预览用时（秒）", ("status",)),
    "keymind_voice_e2e_paint_ms": ("语音输入至候选绘制用时（毫秒）", ()),
}
_SECONDS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 15, 30, 60)
_EMPTY = (b"", "text/plain; version=0.0.4; charset=utf-8")


class _SafeSpan:
    """仅隔离追踪器的异常。业务异常和任务取消必须原样传播。"""

    def __init__(self, scope):
        self.scope = scope

    def __enter__(self):
        try:
            return self.scope.__enter__()
        except Exception:
            self.scope = None

    def __exit__(self, *exc):
        if self.scope is not None:
            with suppress(Exception):
                self.scope.__exit__(*exc)
        return False

    async def __aenter__(self):
        return self.__enter__()

    async def __aexit__(self, *exc):
        return self.__exit__(*exc)


def safe_span(sink: TelemetrySink, name: str, attributes: Mapping[str, object]):
    """非内置的端口实现也可能在创建、进入或退出 span 时失败。"""
    with suppress(Exception):
        scope = sink.span(name, attributes)
        return scope if isinstance(scope, _SafeSpan) else _SafeSpan(scope)
    return nullcontext()


class CompositeTelemetrySink:
    """每个实例独享注册表。追踪与指标可分别缺席，抓取时才序列化。"""

    def __init__(self, *, tracer=None, registry=None):
        self.tracer = tracer
        self.registry = registry
        self._metrics = {}
        self._prom = None
        if tracer is None:
            with suppress(Exception):
                from opentelemetry import trace

                self.tracer = trace.get_tracer("keymind.harness")
        with suppress(Exception):
            import prometheus_client as prom

            if registry is None:
                self.registry = prom.CollectorRegistry()
            self._prom = prom
            for name, (help_text, keys) in _COUNTERS.items():
                with suppress(Exception):
                    metric = prom.Counter(name, help_text, keys, registry=self.registry)
                    self._metrics[name] = (metric, keys)
            for name, (help_text, keys) in _HISTOGRAMS.items():
                with suppress(Exception):
                    scale = 1000 if name.endswith("_ms") else 1
                    metric = prom.Histogram(
                        name,
                        help_text,
                        keys,
                        registry=self.registry,
                        buckets=[s * scale for s in _SECONDS],
                    )
                    self._metrics[name] = (metric, keys)

    def span(self, name: str, attributes: Mapping[str, object] | None = None):
        if self.tracer is not None:
            with suppress(Exception):
                # 供应商异常可能携带输入原文，禁止 SDK 自动采集异常正文。
                scope = self.tracer.start_as_current_span(
                    name,
                    attributes=attributes,
                    record_exception=False,
                    set_status_on_exception=False,
                )
                return _SafeSpan(scope)
        return nullcontext()

    def _sample(self, name, labels):
        # 只使用声明过的标签，避免意外导出会话编号或原始转写。
        metric, keys = self._metrics[name]
        if not keys:
            return metric
        return metric.labels(*((labels or {}).get(key, "unknown") for key in keys))

    def inc_counter(
        self, name: str, labels: Labels | None = None, amount: float = 1.0
    ) -> None:
        with suppress(Exception):
            self._sample(name, labels).inc(amount)

    def observe_histogram(
        self, name: str, value: float, labels: Labels | None = None
    ) -> None:
        with suppress(Exception):
            self._sample(name, labels).observe(value)

    def set_gauge(self, name: str, value: float, labels: Labels | None = None) -> None:
        with suppress(Exception):
            if name not in self._metrics:
                keys = tuple(sorted(labels or ()))
                metric = self._prom.Gauge(name, name, keys, registry=self.registry)
                self._metrics[name] = (metric, keys)
            self._sample(name, labels).set(value)

    def render_prometheus_metrics(self) -> tuple[bytes, str]:
        with suppress(Exception):
            payload = self._prom.generate_latest(self.registry)
            return payload, self._prom.CONTENT_TYPE_LATEST
        return _EMPTY


@lru_cache(maxsize=1)
def default_telemetry() -> CompositeTelemetrySink:
    """装配入口和指标端点可复用同一个进程内实例。"""
    return CompositeTelemetrySink()


def render_prometheus_metrics() -> tuple[bytes, str]:
    return default_telemetry().render_prometheus_metrics()
