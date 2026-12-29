"""运行时端口与单进程默认实现，仅依赖标准库。"""

import math
import secrets
import time
from collections import OrderedDict, deque
from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager, AbstractContextManager, nullcontext
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from threading import Lock
from typing import Protocol, runtime_checkable

RunKey = tuple[str, str]
Callback = Callable[[], None]
Clock = Callable[[], float]
Labels = Mapping[str, str]


@dataclass
class RunRecord:
    """只保存可序列化状态。任务句柄和唤醒信号由编排器持有。"""

    session_id: str
    turn_id: str
    created_at: float = field(default_factory=time.time)
    finished: bool = False
    status: str = "ok"
    events: list[dict] = field(default_factory=list)


@runtime_checkable
class RunStore(Protocol):
    def get(self, session_id: str, turn_id: str) -> RunRecord | None: ...
    def put(self, record: RunRecord) -> None: ...
    def append_event(self, session_id: str, turn_id: str, event: dict) -> int: ...
    def list_events(self, session_id: str, turn_id: str, cursor: int = 0) -> list[dict]: ...
    def delete_expired(self, ttl_s: float = 900, *, now: float | None = None) -> int: ...
    def count(self) -> int: ...
    def active_sessions(self) -> set[str]: ...


class InMemoryRunStore:
    """按完整快照读写。SSE 游标为已读条数，追加返回下次续读的游标。"""

    def __init__(self):
        self._runs: dict[RunKey, RunRecord] = {}
        self._lock = Lock()

    def get(self, session_id: str, turn_id: str) -> RunRecord | None:
        with self._lock:
            return deepcopy(self._runs.get((session_id, turn_id)))

    def put(self, record: RunRecord) -> None:
        with self._lock:
            self._runs[record.session_id, record.turn_id] = deepcopy(record)

    def append_event(self, session_id: str, turn_id: str, event: dict) -> int:
        with self._lock:
            events = self._runs[session_id, turn_id].events
            events.append(deepcopy(event))
            return len(events)

    def list_events(self, session_id: str, turn_id: str, cursor: int = 0) -> list[dict]:
        if cursor < 0:
            raise ValueError("游标不能为负数")
        with self._lock:
            record = self._runs.get((session_id, turn_id))
            return deepcopy(record.events[cursor:]) if record else []

    def delete_expired(self, ttl_s: float = 900, *, now: float | None = None) -> int:
        if not math.isfinite(ttl_s) or ttl_s < 0:
            raise ValueError("轮次有效期无效")
        cutoff = (time.time() if now is None else now) - ttl_s
        with self._lock:
            expired = [
                key for key, run in self._runs.items()
                if run.finished and run.created_at <= cutoff
            ]
            for key in expired:
                del self._runs[key]
            return len(expired)

    def count(self) -> int:
        with self._lock:
            return len(self._runs)

    def active_sessions(self) -> set[str]:
        """保留仍可续读的已结束轮次所属会话。"""
        with self._lock:
            return {session for session, _ in self._runs}


@runtime_checkable
class TicketStore(Protocol):
    def issue(self, ttl_s: float = 30.0, max_size: int = 200) -> str: ...
    def consume(self, ticket: str) -> bool: ...


class InMemoryTicketStore:
    def __init__(self, *, clock: Clock = time.monotonic):
        self._clock = clock
        self._tickets: dict[str, float] = {}
        self._lock = Lock()

    def issue(self, ttl_s: float = 30.0, max_size: int = 200) -> str:
        if type(max_size) is not int or max_size < 1:
            raise ValueError("票据容量无效")
        if not math.isfinite(ttl_s) or ttl_s < 0:
            raise ValueError("票据有效期无效")
        with self._lock:
            now = self._clock()
            # 有效期可逐次指定，先清理所有过期项，再按签发顺序淘汰。
            self._tickets = {k: v for k, v in self._tickets.items() if v > now}
            while len(self._tickets) >= max_size:
                del self._tickets[next(iter(self._tickets))]
            ticket = secrets.token_urlsafe()
            self._tickets[ticket] = now + ttl_s
            return ticket

    def consume(self, ticket: str) -> bool:
        with self._lock:
            expiry = self._tickets.pop(ticket, None)
            return expiry is not None and expiry > self._clock()


@runtime_checkable
class CancelBus(Protocol):
    def publish_cancel(self, session_id: str, turn_id: str) -> None: ...
    def subscribe(self, session_id: str, turn_id: str, callback: Callback) -> Callback: ...
    def is_cancelled(self, session_id: str, turn_id: str) -> bool: ...


class InMemoryCancelBus:
    """取消通知只发一次，保留期内补订立即触发。订阅方在轮次结束时退订。"""

    def __init__(self, ttl_s: float = 900, *, clock: Clock = time.monotonic):
        if not math.isfinite(ttl_s) or ttl_s <= 0:
            raise ValueError("取消标记有效期无效")
        self._clock = clock
        self._ttl_s = ttl_s
        self._cancelled: OrderedDict[RunKey, float] = OrderedDict()
        self._subscribers: dict[RunKey, dict[object, Callback]] = {}
        self._lock = Lock()

    def _prune(self) -> None:
        now = self._clock()
        while self._cancelled and next(iter(self._cancelled.values())) <= now:
            self._cancelled.popitem(last=False)

    def publish_cancel(self, session_id: str, turn_id: str) -> None:
        key = (session_id, turn_id)
        with self._lock:
            self._prune()
            if key in self._cancelled:
                return
            self._cancelled[key] = self._clock() + self._ttl_s
            callbacks = self._subscribers.pop(key, {})
        # 在锁外通知，允许回调查询取消状态或退订。
        errors = []
        for callback in callbacks.values():
            try:
                callback()
            except Exception as exc:
                errors.append(exc)
        if errors:
            raise ExceptionGroup("取消回调失败", errors)

    def subscribe(self, session_id: str, turn_id: str, callback: Callback) -> Callback:
        key = (session_id, turn_id)
        token = object()
        with self._lock:
            self._prune()
            cancelled = key in self._cancelled
            if not cancelled:
                self._subscribers.setdefault(key, {})[token] = callback
        if cancelled:
            callback()

        def unsubscribe() -> None:
            with self._lock:
                if listeners := self._subscribers.get(key):
                    listeners.pop(token, None)
                    if not listeners:
                        del self._subscribers[key]

        return unsubscribe

    def is_cancelled(self, session_id: str, turn_id: str) -> bool:
        with self._lock:
            self._prune()
            return (session_id, turn_id) in self._cancelled


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    remaining: int
    retry_after_s: float
    tier: str


@runtime_checkable
class RateLimiter(Protocol):
    def check(self, tier: str, client_key: str) -> RateLimitDecision: ...


class InMemoryRateLimiter:
    """每档配置为 (请求数, 窗口秒数)，未覆盖的档位沿用现有 POST 窗口。"""

    def __init__(
        self,
        tiers: Mapping[str, tuple[int, float]] | None = None,
        *,
        clock: Clock = time.monotonic,
    ):
        self._clock = clock
        self._tiers = dict.fromkeys(("read", "preview", "voice", "agent"), (480, 60.0))
        self._tiers.update(tiers or {})
        for limit, window in self._tiers.values():
            if type(limit) is not int or limit < 1:
                raise ValueError("限流次数无效")
            if not math.isfinite(window) or window <= 0:
                raise ValueError("限流窗口无效")
        self._hits: dict[str, OrderedDict[str, deque[float]]] = {
            tier: OrderedDict() for tier in self._tiers
        }
        self._lock = Lock()

    def check(self, tier: str, client_key: str) -> RateLimitDecision:
        limit, window = self._tiers[tier]
        with self._lock:
            now = self._clock()
            clients = self._hits[tier]
            # 按最近一次放行时间排序，顺带释放不再访问的客户端。
            while clients and next(iter(clients.values()))[-1] <= now - window:
                clients.popitem(last=False)
            hits = clients.setdefault(client_key, deque())
            while hits and hits[0] <= now - window:
                hits.popleft()
            if len(hits) >= limit:
                return RateLimitDecision(False, 0, hits[0] + window - now, tier)
            hits.append(now)
            clients.move_to_end(client_key)
            return RateLimitDecision(True, limit - len(hits), 0.0, tier)


@runtime_checkable
class CostBreaker(Protocol):
    def allow(self, estimated_tokens: int = 0) -> bool: ...
    def record(self, input_tokens: int, output_tokens: int, cost_rmb: float) -> None: ...
    def snapshot(self) -> dict: ...


class InMemoryCostBreaker:
    """按本地自然日累计。用十进制保留单次模型调用低于一分的估算费用。"""

    def __init__(
        self,
        daily_token_limit: int = 2_000_000,
        daily_cost_rmb_limit: float = 50.0,
        *,
        today: Callable[[], date] = date.today,
    ):
        self._today = today
        self._token_limit = daily_token_limit
        self._cost_limit = Decimal(str(daily_cost_rmb_limit))
        if type(daily_token_limit) is not int or daily_token_limit < 0:
            raise ValueError("每日用量上限无效")
        if not self._cost_limit.is_finite() or self._cost_limit < 0:
            raise ValueError("每日费用上限无效")
        self._day: date | None = None
        self._lock = Lock()
        self._rollover()

    def _rollover(self) -> None:
        day = self._today()
        if day != self._day:
            self._day = day
            self._tokens = 0
            self._cost = Decimal(0)

    def allow(self, estimated_tokens: int = 0) -> bool:
        if type(estimated_tokens) is not int or estimated_tokens < 0:
            raise ValueError("预估用量无效")
        with self._lock:
            self._rollover()
            return (
                self._tokens < self._token_limit
                and self._tokens + estimated_tokens <= self._token_limit
                and self._cost < self._cost_limit
            )

    def record(self, input_tokens: int, output_tokens: int, cost_rmb: float) -> None:
        cost = Decimal(str(cost_rmb))
        if any(type(n) is not int or n < 0 for n in (input_tokens, output_tokens)):
            raise ValueError("模型用量无效")
        if not cost.is_finite() or cost < 0:
            raise ValueError("模型费用无效")
        with self._lock:
            self._rollover()
            self._tokens += input_tokens + output_tokens
            self._cost += cost

    def snapshot(self) -> dict:
        with self._lock:
            self._rollover()
            return {
                "date": str(self._day),
                "tokens": self._tokens,
                "cost_rmb": float(self._cost),
            }


class _Span(AbstractContextManager, AbstractAsyncContextManager, Protocol):
    pass


@runtime_checkable
class TelemetrySink(Protocol):
    def span(self, name: str, attributes: Mapping[str, object] | None = None) -> _Span: ...
    def inc_counter(
        self, name: str, labels: Labels | None = None, amount: float = 1.0
    ) -> None: ...
    def observe_histogram(
        self, name: str, value: float, labels: Labels | None = None
    ) -> None: ...
    def set_gauge(self, name: str, value: float, labels: Labels | None = None) -> None: ...


class NoOpTelemetrySink:
    def span(self, name: str, attributes: Mapping[str, object] | None = None) -> _Span:
        return nullcontext()

    def inc_counter(
        self, name: str, labels: Labels | None = None, amount: float = 1.0
    ) -> None:
        pass

    def observe_histogram(
        self, name: str, value: float, labels: Labels | None = None
    ) -> None:
        pass

    def set_gauge(self, name: str, value: float, labels: Labels | None = None) -> None:
        pass


@dataclass(frozen=True)
class QueueJob:
    jobId: str
    kind: str
    payload: dict
    createdAt: float = field(default_factory=time.time)


@runtime_checkable
class AsyncQueue(Protocol):
    async def enqueue(self, job: QueueJob) -> None: ...
    async def dequeue(self) -> QueueJob | None: ...
    async def ack(self, job_id: str) -> None: ...
    async def size(self) -> int: ...
    async def dead_letter(self, job_id: str, reason: str = "") -> None: ...


class InMemoryAsyncQueue:
    """单事件循环 FIFO。空队列立即返回 None，size 只计等待中的任务。"""

    def __init__(self):
        self._pending: OrderedDict[str, QueueJob] = OrderedDict()
        self._inflight: dict[str, QueueJob] = {}
        self.dead_letters: list[tuple[QueueJob, str]] = []

    async def enqueue(self, job: QueueJob) -> None:
        if job.jobId in self._pending or job.jobId in self._inflight:
            raise ValueError("重复的任务编号")
        self._pending[job.jobId] = deepcopy(job)

    async def dequeue(self) -> QueueJob | None:
        if not self._pending:
            return None
        job_id, job = self._pending.popitem(last=False)
        self._inflight[job_id] = job
        return deepcopy(job)

    async def ack(self, job_id: str) -> None:
        del self._inflight[job_id]

    async def size(self) -> int:
        return len(self._pending)

    async def dead_letter(self, job_id: str, reason: str = "") -> None:
        self.dead_letters.append((self._inflight.pop(job_id), reason))
