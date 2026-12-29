"""Wave 0 的共享运行时端口。仅显式指定 URL 时才构造 Redis 连接池。"""

import json
import logging
import math
import secrets
import time
from collections.abc import Callable, Mapping
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from threading import Event, Lock, Thread, current_thread
from urllib.parse import quote, unquote

from backend.domain import ports
from backend.domain.contracts import HarnessPolicy
from backend.domain.ports import Callback, RateLimitDecision, RunRecord
from backend.infrastructure.task_queue import RedisAsyncQueue


def _encode(value) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _text(value: bytes | str) -> str:
    return value.decode() if isinstance(value, bytes) else value


def _pair(first: str, second: str) -> str:
    return f"{quote(first, safe='')}:{quote(second, safe='')}"


def _expiry(seconds: float) -> dict[str, int]:
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("有效期无效")
    if seconds == int(seconds):
        return {"ex": int(seconds)}
    return {"px": math.ceil(seconds * 1000)}


class RedisRunStore:
    """按轮次保存元数据与独立的 SSE 日志。非正常退出的轮次由空闲 TTL 兜底。"""

    _prefix = "keymind:run:"
    # WATCH 的 EXEC 丢失响应时，redis-py 可能自动重复整个事务。
    # 用一次脚本完成非幂等追加，禁止在结果不明时重试 RPUSH。
    _append = """
    if redis.call('EXISTS', KEYS[1]) == 0 then return 0 end
    local cursor = redis.call('RPUSH', KEYS[2], ARGV[1])
    redis.call('PEXPIRE', KEYS[1], ARGV[2])
    redis.call('PEXPIRE', KEYS[2], ARGV[2])
    return cursor
    """

    def __init__(self, client, ttl_s: float = 900):
        self._client = client
        self._expiry = _expiry(ttl_s)
        self._ttl_ms = math.ceil(ttl_s * 1000)

    def _keys(self, session_id: str, turn_id: str) -> tuple[str, str]:
        suffix = _pair(session_id, turn_id)
        return self._prefix + suffix, "keymind:events:" + suffix

    def get(self, session_id: str, turn_id: str) -> RunRecord | None:
        key, events = self._keys(session_id, turn_id)
        with self._client.pipeline() as pipe:
            data, rows = pipe.get(key).lrange(events, 0, -1).execute()
        if data is None:
            return None
        return RunRecord(**json.loads(data), events=[json.loads(row) for row in rows])

    def put(self, record: RunRecord) -> None:
        key, events = self._keys(record.session_id, record.turn_id)
        metadata = vars(record).copy()
        rows = metadata.pop("events")
        data = _encode(metadata)

        def save(pipe):
            # 更新 finished/status 时，旧快照不能抹掉其他 worker 已追加的事件。
            existing = pipe.lrange(events, 0, len(rows) - 1) if rows else []
            if any(json.loads(old) != new for old, new in zip(existing, rows)):
                raise ValueError("已发布的轮次事件不可改写")
            tail = [_encode(row) for row in rows[len(existing):]]
            pipe.multi()
            pipe.set(key, data, **self._expiry)
            if tail:
                pipe.rpush(events, *tail)
            pipe.pexpire(events, self._ttl_ms)

        self._client.transaction(save, key, events)

    def append_event(self, session_id: str, turn_id: str, event: dict) -> int:
        key, events = self._keys(session_id, turn_id)
        cursor = self._client.eval(self._append, 2, key, events, _encode(event), self._ttl_ms)
        if not cursor:
            raise KeyError((session_id, turn_id))
        return cursor

    def list_events(self, session_id: str, turn_id: str, cursor: int = 0) -> list[dict]:
        if cursor < 0:
            raise ValueError("游标不能为负数")
        _, events = self._keys(session_id, turn_id)
        return [json.loads(row) for row in self._client.lrange(events, cursor, -1)]

    def _runs(self) -> set[str]:
        # SCAN 允许重复返回同一键，且不阻塞其他请求。
        return {_text(k) for k in self._client.scan_iter(match=self._prefix + "*")}

    def delete_expired(self, ttl_s: float = 900, *, now: float | None = None) -> int:
        if not math.isfinite(ttl_s) or ttl_s < 0:
            raise ValueError("轮次有效期无效")
        cutoff = (time.time() if now is None else now) - ttl_s

        def remove(pipe):
            data = pipe.get(key)
            if data is not None:
                meta = json.loads(data)
                if meta["finished"] and meta["created_at"] <= cutoff:
                    pipe.multi()
                    pipe.delete(key, "keymind:events:" + key.removeprefix(self._prefix))
                    return True
            return False

        deleted = 0
        for key in self._runs():
            deleted += self._client.transaction(remove, key, value_from_callable=True)
        return deleted

    def count(self) -> int:
        return len(self._runs())

    def active_sessions(self) -> set[str]:
        return {unquote(key.removeprefix(self._prefix).split(":", 1)[0]) for key in self._runs()}


class RedisTicketStore:
    """按签发顺序限制存量。WATCH 检测并发签发或消费，MGET 一次排除所有已过期票。"""

    _pool = "keymind:tickets"
    _prefix = "keymind:ticket:"

    def __init__(self, client):
        self._client = client

    def issue(self, ttl_s: float = 30.0, max_size: int = 200) -> str:
        if type(max_size) is not int or max_size < 1:
            raise ValueError("票据容量无效")
        if not math.isfinite(ttl_s) or ttl_s < 0:
            raise ValueError("票据有效期无效")
        ticket = secrets.token_urlsafe()
        key = self._prefix + ticket

        def insert(pipe):
            keys = pipe.lrange(self._pool, 0, -1)
            if any(_text(item) == key for item in keys):
                return  # 首次提交成功但响应丢失，重试不得重复占用容量。
            values = pipe.mget(keys) if keys else []
            live = [k for k, value in zip(keys, values) if value is not None]
            overflow = max(0, len(live) + 1 - max_size)
            ttl_ms = max(pipe.pttl(self._pool), math.ceil(ttl_s * 1000))
            pipe.multi()
            if overflow:
                pipe.delete(*live[:overflow])
            pipe.delete(self._pool)
            if ttl_s:
                pipe.set(key, "1", **_expiry(ttl_s))
                live.append(key)
            if live[overflow:]:
                pipe.rpush(self._pool, *live[overflow:])
                pipe.pexpire(self._pool, ttl_ms)

        self._client.transaction(insert, self._pool)
        return ticket

    def consume(self, ticket: str) -> bool:
        from redis.exceptions import ResponseError

        key = self._prefix + ticket
        with self._client.pipeline() as pipe:
            try:
                result, _ = pipe.getdel(key).lrem(self._pool, 1, key).execute()
            except ResponseError as exc:
                if "unknown command" not in str(exc).lower() or "getdel" not in str(exc).lower():
                    raise
                # 旧版 Redis 的 GET 和 DEL 也必须在同一次原子操作内完成。
                script = "local v=redis.call('GET',KEYS[1]); redis.call('DEL',KEYS[1]); return v"
                result, _ = pipe.eval(script, 1, key).lrem(self._pool, 1, key).execute()
        return result is not None


class RedisCancelBus:
    """一个进程共享一条模式订阅。回调在订阅线程执行，异步调用方需线程安全地唤醒任务。"""

    _prefix = "keymind:cancel:"

    def __init__(self, client, ttl_s: float = 900):
        self._client = client
        self._expiry = _expiry(ttl_s)
        self._lock = Lock()
        self._callbacks: dict[str, dict[object, Callback]] = {}
        self._listener: tuple[Thread, Event] | None = None

    def publish_cancel(self, session_id: str, turn_id: str) -> None:
        channel = self._prefix + _pair(session_id, turn_id)

        def publish(pipe):
            if not pipe.exists(channel):
                pipe.multi()
                pipe.set(channel, "1", **self._expiry)
                pipe.publish(channel, "1")

        self._client.transaction(publish, channel)

    def _notify(self, channel: str) -> None:
        with self._lock:
            callbacks = self._callbacks.pop(channel, {})
        for callback in callbacks.values():
            try:
                callback()
            except Exception:
                logging.getLogger(__name__).exception("取消通知失败")

    def _poll(self, pubsub, stop: Event) -> None:
        from redis.exceptions import RedisError

        # redis-py 重连时会自动重新 PSUBSCRIBE。广播不持久，重连后须补查标记。
        replay = False
        try:
            while not stop.is_set():
                try:
                    message = pubsub.get_message(timeout=0.1)
                    if message and message["type"] == "pmessage":
                        self._notify(_text(message["channel"]))
                    if replay or (message and message["type"] == "psubscribe"):
                        with self._lock:
                            channels = list(self._callbacks)
                        if channels:
                            for channel, marker in zip(channels, self._client.mget(channels)):
                                if marker is not None:
                                    self._notify(channel)
                        replay = False
                except RedisError:
                    if not replay:
                        logging.getLogger(__name__).warning("取消订阅中断，等待重连")
                    replay = True
                    stop.wait(0.25)
        finally:
            pubsub.close()

    def _listen(self) -> tuple[Thread, Event]:
        pubsub = self._client.pubsub()
        try:
            pubsub.psubscribe(self._prefix + "*")
            # 先等订阅生效再检查持久标记，避免两个连接间的竞态。
            ack = pubsub.get_message(timeout=2)
            if not ack or ack["type"] != "psubscribe":
                raise TimeoutError("未收到取消订阅确认")
            stop = Event()
            thread = Thread(target=self._poll, args=(pubsub, stop), daemon=True, name="keymind-cancel")
            thread.start()
            return thread, stop
        except BaseException:
            pubsub.close()
            raise

    def subscribe(self, session_id: str, turn_id: str, callback: Callback) -> Callback:
        channel = self._prefix + _pair(session_id, turn_id)
        token = object()
        with self._lock:
            if self._listener is None or not self._listener[0].is_alive():
                self._listener = self._listen()
            cancelled = self.is_cancelled(session_id, turn_id)
            if not cancelled:
                self._callbacks.setdefault(channel, {})[token] = callback
        if cancelled:
            callback()

        def unsubscribe():
            with self._lock:
                if listeners := self._callbacks.get(channel):
                    listeners.pop(token, None)
                    if not listeners:
                        del self._callbacks[channel]

        return unsubscribe

    def is_cancelled(self, session_id: str, turn_id: str) -> bool:
        return bool(self._client.exists(self._prefix + _pair(session_id, turn_id)))

    def close(self) -> None:
        with self._lock:
            listener, self._listener = self._listener, None
            self._callbacks.clear()
        if listener is not None:
            thread, stop = listener
            stop.set()
            if thread is not current_thread():
                thread.join()


# 服务端统一计时。Lua 数字返回到 RESP 会截断为整数，重试时间用微秒传出。
_SLIDING_WINDOW = """
local clock = redis.call('TIME')
local now = tonumber(clock[1]) * 1000000 + tonumber(clock[2])
local limit, window = tonumber(ARGV[1]), tonumber(ARGV[2])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - window)
local count = redis.call('ZCARD', KEYS[1])
if count >= limit then
    local first = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
    return {0, 0, tonumber(first[2]) + window - now}
end
redis.call('ZADD', KEYS[1], now, ARGV[3])
redis.call('EXPIRE', KEYS[1], math.ceil(window / 1000000))
return {1, limit - count - 1, 0}
"""


class RedisRateLimiter:
    def __init__(self, client, tiers: Mapping[str, tuple[int, float]] | None = None):
        self._client = client
        self._tiers = dict.fromkeys(("read", "preview", "voice", "agent"), (480, 60.0))
        self._tiers.update(tiers or {})
        for limit, window in self._tiers.values():
            if type(limit) is not int or limit < 1:
                raise ValueError("限流次数无效")
            if not math.isfinite(window) or window <= 0:
                raise ValueError("限流窗口无效")

    def check(self, tier: str, client_key: str) -> RateLimitDecision:
        limit, window = self._tiers[tier]
        key = "keymind:rate:" + _pair(tier, client_key)
        allowed, remaining, retry_us = self._client.eval(
            _SLIDING_WINDOW, 1, key, limit, math.ceil(window * 1_000_000), secrets.token_hex(16)
        )
        return RateLimitDecision(bool(allowed), remaining, retry_us / 1_000_000, tier)


class RedisCostBreaker:
    """与内存实现一致，按本地自然日核算，跨进程需配置相同时区。"""

    def __init__(
        self,
        client,
        daily_token_limit: int = 2_000_000,
        daily_cost_rmb_limit: float = 50.0,
        *,
        today: Callable[[], date] = date.today,
    ):
        self._client = client
        self._today = today
        self._token_limit = daily_token_limit
        self._cost_limit = Decimal(str(daily_cost_rmb_limit))
        if type(daily_token_limit) is not int or daily_token_limit < 0:
            raise ValueError("每日用量上限无效")
        if not self._cost_limit.is_finite() or self._cost_limit < 0:
            raise ValueError("每日费用上限无效")

    def _read(self) -> tuple[str, int, Decimal]:
        day = str(self._today())
        key = "keymind:cost:" + day
        cost, tokens = self._client.mget([key, key + ":tokens"])
        return day, int(tokens or 0), Decimal(_text(cost or "0"))

    def allow(self, estimated_tokens: int = 0) -> bool:
        if type(estimated_tokens) is not int or estimated_tokens < 0:
            raise ValueError("预估用量无效")
        _, tokens, cost = self._read()
        return (
            tokens < self._token_limit and tokens + estimated_tokens <= self._token_limit
            and cost < self._cost_limit
        )

    def record(self, input_tokens: int, output_tokens: int, cost_rmb: float) -> None:
        if any(type(n) is not int or n < 0 for n in (input_tokens, output_tokens)):
            raise ValueError("模型用量无效")
        if not math.isfinite(cost_rmb) or cost_rmb < 0:
            raise ValueError("模型费用无效")
        key = "keymind:cost:" + str(self._today())
        with self._client.pipeline() as pipe:
            pipe.incrby(key + ":tokens", input_tokens + output_tokens)
            pipe.incrbyfloat(key, cost_rmb)
            pipe.expire(key, 172800)
            pipe.expire(key + ":tokens", 172800)
            pipe.execute()

    def snapshot(self) -> dict:
        day, tokens, cost = self._read()
        return {"date": day, "tokens": tokens, "cost_rmb": float(cost)}


@dataclass(frozen=True)
class RuntimePorts:
    run_store: ports.RunStore
    ticket_store: ports.TicketStore
    cancel_bus: ports.CancelBus
    rate_limiter: ports.RateLimiter
    cost_breaker: ports.CostBreaker
    queue: ports.AsyncQueue
    _resources: AsyncExitStack = field(default_factory=AsyncExitStack, repr=False, compare=False)

    async def aclose(self) -> None:
        """在消费者停止之后关闭订阅线程与两个连接池。"""
        await self._resources.aclose()


def build_runtime_ports(
    redis_url: str | None = None, *, policy: HarnessPolicy | None = None
) -> RuntimePorts:
    policy = policy or HarnessPolicy.default()
    limits = (policy.daily_token_limit, policy.daily_cost_rmb_limit)
    if not redis_url or not redis_url.strip():
        return RuntimePorts(
            ports.InMemoryRunStore(), ports.InMemoryTicketStore(), ports.InMemoryCancelBus(),
            ports.InMemoryRateLimiter(), ports.InMemoryCostBreaker(*limits), ports.InMemoryAsyncQueue(),
        )

    from redis import Redis
    from redis.asyncio import Redis as AsyncRedis
    from redis.asyncio.retry import Retry as AsyncRetry
    from redis.backoff import NoBackoff
    from redis.retry import Retry

    # 连接中断时不自动重放 INCRBY、RPUSH 等非幂等写入，也不静默切换到孤立内存。
    options = dict(decode_responses=True, socket_connect_timeout=2, socket_timeout=3)
    client = Redis.from_url(redis_url.strip(), retry=Retry(NoBackoff(), 0), **options)
    async_client = AsyncRedis.from_url(redis_url.strip(), retry=AsyncRetry(NoBackoff(), 0), **options)
    bus = RedisCancelBus(client)
    resources = AsyncExitStack()
    resources.callback(client.close)
    resources.push_async_callback(async_client.aclose)
    resources.callback(bus.close)
    return RuntimePorts(
        RedisRunStore(client), RedisTicketStore(client), bus, RedisRateLimiter(client),
        RedisCostBreaker(client, *limits), RedisAsyncQueue(async_client), resources,
    )
