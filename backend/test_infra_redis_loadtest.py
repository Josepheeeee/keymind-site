"""Wave 1-5 离线回归。仅使用内存替身、进程内 ASGI 和临时 SQLite 副本。"""

import asyncio
import fnmatch
import json
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path
from queue import Empty, Queue
from tempfile import TemporaryDirectory
from threading import Event, RLock
from unittest.mock import Mock, patch

import yaml
from redis.exceptions import ConnectionError as RedisConnectionError, ResponseError
from starlette.responses import Response

from backend.domain import ports
from backend.domain.contracts import HarnessPolicy
from backend.experimental_v3.schema import DDL
from backend.infrastructure.redis_store import (
    RedisCancelBus,
    RedisCostBreaker,
    RedisRateLimiter,
    RedisRunStore,
    RedisTicketStore,
    build_runtime_ports,
)
from backend.infrastructure.task_queue import RedisAsyncQueue, TaskWorker
from backend.tools.audit_v3_indexes import audit_v3_indexes
from deploy.loadtest import fault_drill, mixed_load

ROOT = Path(__file__).resolve().parents[1]


class _Pipeline:
    """WATCH 期间读命令立即执行，MULTI 之后按顺序在同一把锁内提交。"""

    def __init__(self, client, *, watching=False):
        self.client = client
        self.watching = watching
        self.commands = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.commands.clear()

    def multi(self):
        self.watching = False

    def __getattr__(self, name):
        def call(*args, **kwargs):
            if self.watching:
                return getattr(self.client, name)(*args, **kwargs)
            self.commands.append((name, args, kwargs))
            return self
        return call

    def execute(self):
        commands, self.commands = self.commands, []
        with self.client.lock:
            return [getattr(self.client, name)(*args, **kwargs) for name, args, kwargs in commands]


class _PubSub:
    def __init__(self, client):
        self.client = client
        self.inbox = Queue()

    def psubscribe(self, pattern):
        self.pattern = pattern
        self.client.listeners.add(self)
        self.inbox.put({"type": "psubscribe"})

    def get_message(self, timeout):
        try:
            message = self.inbox.get(timeout=timeout)
        except Empty:
            return None
        if isinstance(message, Exception):
            raise message
        return message

    def close(self):
        self.client.listeners.discard(self)


class FakeRedis:
    """共享的内存命令替身，时间由测试推进。无 Redis 进程、网络或 sleep。"""

    def __init__(self):
        self.data = {}
        self.deadlines = {}
        self.now = 0
        self.listeners = set()
        self.messages = []
        self.lock = RLock()
        self.getdel_supported = True

    def pipeline(self):
        return _Pipeline(self)

    def transaction(self, func, *keys, value_from_callable=False):
        with self.lock:
            pipe = _Pipeline(self, watching=True)
            value = func(pipe)
            results = pipe.execute()
            return value if value_from_callable else results

    def delete(self, *keys):
        for key in keys:
            self.data.pop(key, None)
            self.deadlines.pop(key, None)

    def get(self, key):
        if key in self.deadlines and self.deadlines[key] <= self.now:
            self.delete(key)
        return self.data.get(key)

    def exists(self, key):
        return int(self.get(key) is not None)

    def set(self, key, value, ex=None, px=None):
        self.delete(key)
        self.data[key] = value
        if ex is not None or px is not None:
            self.pexpire(key, px if px is not None else ex * 1000)
        return True

    def pttl(self, key):
        if not self.exists(key):
            return -2
        if key not in self.deadlines:
            return -1
        return round((self.deadlines[key] - self.now) * 1000)

    def pexpire(self, key, ms):
        if self.exists(key):
            self.deadlines[key] = self.now + ms / 1000
            return True
        return False

    def expire(self, key, seconds):
        return self.pexpire(key, seconds * 1000)

    def scan_iter(self, match):
        for key in list(self.data):
            if fnmatch.fnmatchcase(key, match) and self.exists(key):
                yield key

    def mget(self, keys):
        return [self.get(key) for key in keys]

    def getdel(self, key):
        if not self.getdel_supported:
            raise ResponseError("unknown command 'GETDEL'")
        value = self.get(key)
        self.delete(key)
        return value

    def incrby(self, key, amount):
        self.data[key] = str(int(self.get(key) or 0) + amount)

    def incrbyfloat(self, key, amount):
        self.data[key] = str(Decimal(self.get(key) or 0) + Decimal(str(amount)))

    def lrange(self, key, start, end):
        return (self.get(key) or [])[start:None if end == -1 else end + 1]

    def rpush(self, key, *values):
        rows = self.get(key) or []
        rows.extend(values)
        self.data[key] = rows
        return len(rows)

    def lrem(self, key, count, value):
        rows = self.get(key) or []
        if value not in rows:
            return 0
        rows.remove(value)
        if not rows:
            self.delete(key)
        return 1

    def lpos(self, key, value):
        rows = self.get(key) or []
        return rows.index(value) if value in rows else None

    def pubsub(self):
        return _PubSub(self)

    def publish(self, channel, message):
        self.messages.append((channel, message))
        for listener in list(self.listeners):
            if fnmatch.fnmatchcase(channel, listener.pattern):
                listener.inbox.put({"type": "pmessage", "channel": channel, "data": message})

    def eval(self, script, numkeys, key, *args):
        with self.lock:
            return self._eval(script, numkeys, key, *args)

    def _eval(self, script, numkeys, key, *args):
        # 按脚本的命令语义返回结果，不在测试环境引入 Lua 运行时。
        if numkeys == 2 and "'RPUSH'" in script and "'PEXPIRE'" in script:
            events, row, ms = args
            if not self.exists(key):
                return 0
            length = self.rpush(events, row)
            self.pexpire(key, ms)
            self.pexpire(events, ms)
            return length
        if numkeys != 1:
            raise AssertionError("预期单键脚本")
        if not args and "'GET'" in script and "'DEL'" in script:
            value = self.get(key)
            self.delete(key)
            return value
        for command in ("TIME", "ZREMRANGEBYSCORE", "ZCARD", "ZRANGE", "ZADD", "EXPIRE"):
            if command not in script:
                raise AssertionError(command)
        limit, window, member = args
        now = round(self.now * 1_000_000)
        hits = self.get(key) or {}
        hits = {k: v for k, v in hits.items() if v > now - window}
        if len(hits) >= limit:
            return [0, 0, min(hits.values()) + window - now]
        hits[member] = now
        self.data[key] = hits
        self.expire(key, (window + 999_999) // 1_000_000)
        return [1, limit - len(hits), 0]

    def close(self):
        pass


class _AsyncPipeline(_Pipeline):
    def __getattr__(self, name):
        call = super().__getattr__(name)
        if not self.watching:
            return call

        async def immediate(*args, **kwargs):
            return call(*args, **kwargs)
        return immediate


class FakeAsyncRedis:
    def __init__(self):
        self.server = FakeRedis()
        self.data = self.server.data

    async def get(self, key):
        return self.server.get(key)

    async def transaction(self, func, *keys):
        pipe = _AsyncPipeline(self.server, watching=True)
        await func(pipe)
        return pipe.execute()

    async def lmove(self, source, dest, src, dst):
        if not self.data.get(source):
            return None
        value = self.data[source].pop(0 if src == "LEFT" else -1)
        rows = self.data.setdefault(dest, [])
        rows.insert(0 if dst == "LEFT" else len(rows), value)
        return value

    async def blmove(self, source, dest, timeout, src, dst):
        self.last_block = timeout
        return await self.lmove(source, dest, src, dst)

    async def llen(self, key):
        return len(self.data.get(key, []))

    async def aclose(self):
        pass


class RedisStoreTests(unittest.TestCase):
    def setUp(self):
        self.client = FakeRedis()

    def test_snapshot_stream_cursor_and_metadata_update(self):
        writer = RedisRunStore(self.client)
        reader = RedisRunStore(self.client)
        record = ports.RunRecord("s:1", "t", events=[{"start": 1}])
        writer.put(record)
        event = {"type": "文本", "data": ["无线"]}
        self.assertEqual(writer.append_event("s:1", "t", event), 2)
        event["data"].clear()
        record.finished = True
        record.status = "cancelled"
        reader.put(record)
        current = reader.get("s:1", "t")
        self.assertEqual((current.finished, current.status), (True, "cancelled"))
        self.assertEqual(current.events, [{"start": 1}, {"type": "文本", "data": ["无线"]}])
        reader.put(current)
        current.events.clear()
        self.assertEqual(reader.list_events("s:1", "t", 1), [{"type": "文本", "data": ["无线"]}])
        self.assertEqual(reader.list_events("s:1", "t", 2), [])
        self.assertIsNone(reader.get("s", "1:t"))
        self.assertEqual(reader.active_sessions(), {"s:1"})
        with self.assertRaises(KeyError):
            reader.append_event("s", "1:t", {})
        with self.assertRaises(ValueError):
            reader.list_events("s:1", "t", -1)
        with self.assertRaises(ValueError):
            reader.put(ports.RunRecord("s:1", "t", events=[{"start": 2}]))

    def test_cleanup_only_finished_runs_and_idle_ttl(self):
        runs = RedisRunStore(self.client, ttl_s=20)
        runs.put(ports.RunRecord("s", "1", created_at=0, finished=True, events=[{}]))
        runs.put(ports.RunRecord("s", "2", created_at=5, finished=True))
        runs.put(ports.RunRecord("active", "1", created_at=0))
        self.assertEqual(runs.count(), 3)
        self.assertEqual(runs.delete_expired(10, now=10), 1)
        self.assertIsNone(runs.get("s", "1"))
        self.assertEqual(runs.list_events("s", "1"), [])
        self.assertEqual(runs.active_sessions(), {"s", "active"})
        self.assertEqual(runs.delete_expired(10, now=16), 1)
        self.assertEqual(runs.active_sessions(), {"active"})
        with self.assertRaises(ValueError):
            runs.delete_expired(-1)
        self.client.now = 15
        runs.append_event("active", "1", {"start": 1})
        self.client.now = 20
        self.assertEqual(runs.count(), 1)
        self.client.now = 35
        self.assertEqual(runs.count(), 0)
        self.assertEqual(runs.list_events("active", "1"), [])

    def test_dropped_append_response_is_not_replayed(self):
        runs = RedisRunStore(self.client)
        runs.put(ports.RunRecord("s", "t"))
        execute = self.client.eval

        def lose_response(*args):
            execute(*args)
            raise RedisConnectionError("响应丢失")

        with patch.object(self.client, "eval", side_effect=lose_response):
            with self.assertRaises(RedisConnectionError):
                runs.append_event("s", "t", {"event": 1})
        self.assertEqual(runs.list_events("s", "t"), [{"event": 1}])

    def test_ticket_expiration_before_cap_and_fifo_eviction(self):
        tickets = RedisTicketStore(self.client)
        first = tickets.issue(ttl_s=20)
        short = tickets.issue(ttl_s=0.5)
        self.client.now = 0.5
        third = tickets.issue(max_size=2)
        self.assertFalse(tickets.consume(short))
        self.assertTrue(tickets.consume(first))
        fourth = tickets.issue(max_size=2)
        fifth = tickets.issue(max_size=2)
        self.assertFalse(tickets.consume(third))
        self.assertTrue(tickets.consume(fourth))
        self.assertTrue(tickets.consume(fifth))
        self.assertFalse(tickets.consume(tickets.issue(ttl_s=0)))
        for opts in ({"max_size": 0}, {"ttl_s": -1}, {"ttl_s": float("nan")}):
            with self.assertRaises(ValueError):
                tickets.issue(**opts)

    def test_atomic_ticket_consumption_across_clients_and_legacy_fallback(self):
        for supported in (True, False):
            self.client.getdel_supported = supported
            ticket = RedisTicketStore(self.client).issue()
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = pool.map(lambda _: RedisTicketStore(self.client).consume(ticket), range(12))
                self.assertEqual(sum(results), 1)

    def test_cross_worker_cancel_unsubscribe_replay_and_ttl(self):
        sender = RedisCancelBus(self.client, 2)
        listener = RedisCancelBus(self.client)
        self.addCleanup(listener.close)
        callback = Mock()
        removed = listener.subscribe("s", "t", callback)
        removed()
        removed()
        observed = []
        done = Event()

        def notify():
            observed.append(listener.is_cancelled("s", "t"))
            done.set()

        listener.subscribe("s", "t", notify)
        listener.subscribe("other", "t", callback)
        sender.publish_cancel("s", "t")
        sender.publish_cancel("s", "t")
        self.assertTrue(done.wait(2))
        self.assertEqual(observed, [True])
        callback.assert_not_called()
        self.assertEqual(self.client.messages, [("keymind:cancel:s:t", "1")])
        self.assertFalse(listener.is_cancelled("other", "t"))
        listener.subscribe("s", "t", callback)
        callback.assert_called_once_with()
        self.client.now = 2
        self.assertFalse(listener.is_cancelled("s", "t"))
        listener.close()
        self.assertFalse(self.client.listeners)

    def test_cancel_callback_failure_does_not_stop_delivery(self):
        bus = RedisCancelBus(self.client)
        self.addCleanup(bus.close)
        observed = Event()
        bus.subscribe("s", "t", Mock(side_effect=RuntimeError))
        bus.subscribe("s", "t", observed.set)
        with self.assertLogs("backend.infrastructure.redis_store", level="ERROR"):
            bus.publish_cancel("s", "t")
            self.assertTrue(observed.wait(2))

    def test_reconnected_subscriber_replays_missed_marker(self):
        bus = RedisCancelBus(self.client)
        self.addCleanup(bus.close)
        observed = Event()
        bus.subscribe("s", "t", observed.set)
        listener, = self.client.listeners
        with self.assertLogs("backend.infrastructure.redis_store", level="WARNING"):
            listener.inbox.put(RedisConnectionError("断连"))
            self.client.set("keymind:cancel:s:t", "1", ex=30)
            listener.inbox.put({"type": "psubscribe"})
            self.assertTrue(observed.wait(2))

    def test_per_client_and_tier_429_until_sliding_window_expires(self):
        tiers = {"voice": (1, 30), "read": (2, 10)}
        a, b = [RedisRateLimiter(self.client, tiers) for _ in range(2)]
        self.assertEqual(a.check("read", "x"), ports.RateLimitDecision(True, 1, 0, "read"))
        self.client.now = 3.25
        self.assertEqual(b.check("read", "x").remaining, 0)
        self.assertEqual(b.check("read", "x"), ports.RateLimitDecision(False, 0, 6.75, "read"))
        self.assertTrue(a.check("read", "y").allowed)
        self.assertTrue(a.check("voice", "x").allowed)
        self.assertTrue(a.check("agent", "x").allowed)
        self.client.now = 10
        self.assertTrue(a.check("read", "x").allowed)
        self.assertEqual(b.check("read", "x").retry_after_s, 3.25)
        self.assertFalse(b.check("voice", "x").allowed)
        self.client.now = 33.25
        self.assertTrue(b.check("voice", "x").allowed)
        with self.assertRaises(ValueError):
            RedisRateLimiter(self.client, {"preview": (1, 0)})

    def test_simultaneous_hits_use_distinct_members(self):
        limiter = RedisRateLimiter(self.client, {"preview": (2, 0.5)})
        for allowed in (True, True, False):
            self.assertEqual(limiter.check("preview", "x").allowed, allowed)
        self.client.now = 0.5
        self.assertTrue(limiter.check("preview", "x").allowed)

    def test_shared_daily_usage_projection_cost_and_rollover(self):
        today = Mock(return_value=date(2026, 12, 31))
        a, b = [RedisCostBreaker(self.client, 30, 1.0, today=today) for _ in range(2)]
        for _ in range(10):
            self.assertTrue(b.allow())
            a.record(1, 1, 0.1)
        self.assertFalse(b.allow())
        self.assertEqual(b.snapshot(), {"date": "2026-12-31", "tokens": 20, "cost_rmb": 1.0})
        self.assertGreater(self.client.pttl("keymind:cost:2026-12-31"), 0)
        today.return_value = date(2027, 1, 1)
        self.assertEqual(a.snapshot(), {"date": "2027-01-01", "tokens": 0, "cost_rmb": 0})
        b.record(25, 3, 0.0001)
        self.assertTrue(a.allow(2))
        self.assertFalse(a.allow(3))
        a.record(2, 0, 0)
        self.assertFalse(a.allow())
        for invalid in ((-1, 1, 0), (1, -1, 0), (1, 1, -1), (0, 0, float("inf"))):
            with self.assertRaises(ValueError):
                a.record(*invalid)
        with self.assertRaises(ValueError):
            b.allow(-1)
        self.client.now += 172800
        self.assertEqual(self.client.data.keys() - set(self.client.deadlines), set())
        self.assertEqual(a.snapshot()["tokens"], 0)


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_zero_service_default_and_policy(self):
        policy = HarnessPolicy(daily_token_limit=5, daily_cost_rmb_limit=0.5)
        with patch("redis.Redis.from_url") as sync, patch("redis.asyncio.Redis.from_url") as async_:
            runtime = build_runtime_ports(None, policy=policy)
            sync.assert_not_called()
            async_.assert_not_called()
        self.assertIsInstance(runtime.run_store, ports.InMemoryRunStore)
        self.assertIsInstance(runtime.ticket_store, ports.InMemoryTicketStore)
        self.assertIsInstance(runtime.cancel_bus, ports.InMemoryCancelBus)
        self.assertIsInstance(runtime.rate_limiter, ports.InMemoryRateLimiter)
        self.assertIsInstance(runtime.cost_breaker, ports.InMemoryCostBreaker)
        self.assertIsInstance(runtime.queue, ports.InMemoryAsyncQueue)
        self.assertFalse(runtime.cost_breaker.allow(6))
        runtime.cost_breaker.record(0, 1, 0.5)
        self.assertFalse(runtime.cost_breaker.allow())
        await runtime.aclose()

    async def test_redis_bundle_protocols_and_shared_clients(self):
        sync, async_ = FakeRedis(), FakeAsyncRedis()
        url = "redis://localhost:6379/0"
        with patch("redis.Redis.from_url", return_value=sync) as create, patch(
            "redis.asyncio.Redis.from_url", return_value=async_
        ) as create_async:
            runtime = build_runtime_ports(url, policy=HarnessPolicy(daily_token_limit=1))
            self.assertEqual(create.call_args.args, (url,))
            self.assertEqual(create_async.call_args.args, (url,))
        for adapter, contract, concrete in (
            (runtime.run_store, ports.RunStore, RedisRunStore),
            (runtime.ticket_store, ports.TicketStore, RedisTicketStore),
            (runtime.cancel_bus, ports.CancelBus, RedisCancelBus),
            (runtime.rate_limiter, ports.RateLimiter, RedisRateLimiter),
            (runtime.cost_breaker, ports.CostBreaker, RedisCostBreaker),
            (runtime.queue, ports.AsyncQueue, RedisAsyncQueue),
        ):
            self.assertIsInstance(adapter, contract)
            self.assertIsInstance(adapter, concrete)
        runtime.cost_breaker.record(1, 0, 0)
        self.assertFalse(runtime.cost_breaker.allow())
        runtime.cancel_bus.subscribe("s", "t", Mock())
        await runtime.aclose()
        self.assertFalse(sync.listeners)

    async def test_client_pools_construct_and_close_without_redis(self):
        # 真实 redis-py 参数与生命周期检查，禁止任何建连尝试。
        with patch("redis.connection.Connection.connect", side_effect=AssertionError), patch(
            "redis.asyncio.connection.Connection.connect", side_effect=AssertionError
        ):
            runtime = build_runtime_ports("redis://localhost:6379/0")
            await runtime.aclose()


class QueueTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = FakeAsyncRedis()
        self.queue = RedisAsyncQueue(self.client)
        self.a = ports.QueueJob("a", "feedback_notify", {"ids": ["v"]}, 0)
        self.b = ports.QueueJob("b", "snapshot_verify", {"rev": "new"}, 1)

    async def test_fifo_ack_duplicate_and_dead_letter(self):
        other = RedisAsyncQueue(self.client, block_s=0.1)
        self.assertIsNone(await self.queue.dequeue())
        await self.queue.enqueue(self.a)
        await self.queue.enqueue(self.b)
        with self.assertRaises(ValueError):
            await other.enqueue(self.a)
        with self.assertRaises(KeyError):
            await other.ack("a")
        self.assertEqual(await other.size(), 2)
        self.a.payload.clear()
        self.assertEqual((await other.dequeue()).payload, {"ids": ["v"]})
        self.assertEqual(self.client.last_block, 0.1)
        self.assertEqual(await self.queue.size(), 1)
        with self.assertRaises(ValueError):
            await self.queue.enqueue(self.a)
        await other.ack("a")
        job = await self.queue.dequeue()
        self.assertEqual(job, self.b)
        job.payload.clear()
        await other.dead_letter("b", "超时")
        failed = json.loads(self.client.data["keymind:queue:dlq"][0])
        self.assertEqual(failed["reason"], "超时")
        self.assertEqual(failed["job"]["payload"], {"rev": "new"})
        self.assertIsNone(await other.dequeue())
        with self.assertRaises(KeyError):
            await self.queue.ack("b")
        with self.assertRaises(KeyError):
            await other.dead_letter("b")
        await self.queue.enqueue(self.a)
        self.assertEqual(await self.queue.size(), 1)

    async def test_crash_recovery_preserves_order(self):
        jobs = [self.a, self.b, ports.QueueJob("c", "replay_audit", {})]
        for job in jobs:
            await self.queue.enqueue(job)
        await self.queue.dequeue()
        await self.queue.dequeue()
        restarted = RedisAsyncQueue(self.client)
        self.assertEqual(await restarted.recover_processing(), 2)
        self.assertEqual(await restarted.recover_processing(), 0)
        for job in jobs:
            self.assertEqual(await restarted.dequeue(), job)
            await restarted.ack(job.jobId)

    async def test_retry_then_ack_or_dlq(self):
        attempts = []

        async def transient(job):
            attempts.append(job.payload.pop("ids"))
            if len(attempts) < 2:
                raise TimeoutError

        async def permanent(job):
            attempts.append(job.jobId)
            raise ValueError("不应泄露异常文本")

        worker = TaskWorker(self.queue, {self.a.kind: transient}, max_retries=2, retry_s=0)
        worker.register(self.b.kind, permanent)
        for job in (self.a, self.b, ports.QueueJob("c", "unknown", {})):
            await self.queue.enqueue(job)
            self.assertTrue(await worker.run_once())
        self.assertFalse(await worker.run_once())
        self.assertEqual(attempts, [["v"], ["v"], "b", "b", "b"])
        reasons = [json.loads(row)["reason"] for row in self.client.data["keymind:queue:dlq"]]
        self.assertEqual(reasons, ["ValueError", "未注册处理器"])
        self.assertEqual(await self.queue.recover_processing(), 0)

    async def test_bounded_worker_drains_inflight_on_stop(self):
        queue = ports.InMemoryAsyncQueue()
        started = []
        both_running, release = asyncio.Event(), asyncio.Event()

        async def handler(job):
            started.append(job.jobId)
            if len(started) == 2:
                both_running.set()
            await release.wait()

        for job_id in "abc":
            await queue.enqueue(ports.QueueJob(job_id, "replay_audit", {}))
        worker = TaskWorker(queue, {"replay_audit": handler}, concurrency=2)
        task = asyncio.create_task(worker.run())
        await asyncio.wait_for(both_running.wait(), timeout=2)
        worker.stop()
        release.set()
        await asyncio.wait_for(task, timeout=2)
        self.assertEqual(started, ["a", "b"])
        self.assertEqual(await queue.size(), 1)
        await queue.enqueue(ports.QueueJob("a", "replay_audit", {}))
        with self.assertRaises(ValueError):
            TaskWorker(queue, concurrency=0)
        with self.assertRaises(ValueError):
            TaskWorker(queue, max_retries=-1)

    async def test_worker_resumes_after_transport_failure(self):
        await self.queue.enqueue(self.a)
        move = self.client.lmove
        calls = []

        async def disconnect_once(*args):
            calls.append("move")
            if len(calls) == 1:
                raise RedisConnectionError("断连")
            return await move(*args)

        async def notify(job):
            calls.append(job.jobId)
            worker.stop()

        worker = TaskWorker(self.queue, {self.a.kind: notify}, poll_s=0.001, retry_s=0)
        with patch.object(self.client, "lmove", disconnect_once), self.assertLogs(
            "backend.infrastructure.task_queue", level="WARNING"
        ):
            await asyncio.wait_for(worker.run(), timeout=2)
        self.assertEqual(calls, ["move", "move", "a"])
        self.assertEqual(await self.queue.recover_processing(), 0)

    async def test_stuck_handler_has_a_deadline(self):
        queue = ports.InMemoryAsyncQueue()
        await queue.enqueue(self.a)

        async def stuck(job):
            await asyncio.Event().wait()

        worker = TaskWorker(queue, {self.a.kind: stuck}, max_retries=0, handler_timeout_s=0.01)
        await asyncio.wait_for(worker.run_once(), timeout=2)
        self.assertEqual(queue.dead_letters, [(self.a, "TimeoutError")])


class DockerTests(unittest.TestCase):
    folder = ROOT / "deploy/docker"

    def test_multi_stage_nonroot_healthcheck_and_proxy(self):
        dockerfile = (self.folder / "Dockerfile").read_text(encoding="utf-8")
        for fragment in (
            "FROM node:24", "pnpm run build", "FROM python:3.12-slim", "backend/requirements.txt",
            "COPY --from=frontend", "/data/snapshots", "HEALTHCHECK", "/api/v1/features",
            "UVICORN_WORKERS", "backend.composition:app",
        ):
            self.assertIn(fragment, dockerfile)
        users = [line for line in dockerfile.splitlines() if line.startswith("USER ")]
        self.assertEqual(users[-1], "USER keymind")
        nginx = (self.folder / "nginx.conf").read_text(encoding="utf-8")
        for fragment in ("keymind-api:8788", "proxy_buffering off", "Upgrade", "/metrics"):
            self.assertIn(fragment, nginx)

    def test_compose_and_observability(self):
        configs = {
            path.relative_to(self.folder).as_posix(): yaml.safe_load(path.read_text(encoding="utf-8"))
            for path in self.folder.rglob("*.yml")
        }
        services = configs["docker-compose.yml"]["services"]
        self.assertIn("nginx", services)
        self.assertEqual(services["redis"]["image"], "redis:7-alpine")
        self.assertIn("healthcheck", services["redis"])
        self.assertIn("mem_limit", services["redis"])
        api = services["keymind-api"]
        for setting in ("KEYMIND_REDIS_URL", "REDIS_URL", "UVICORN_WORKERS"):
            self.assertIn(setting, api["environment"])
        self.assertTrue(any("/data/snapshots:ro" in v for v in api["volumes"]))
        for service in ("prometheus", "grafana"):
            self.assertEqual(services[service]["profiles"], ["observability"])
        scrape, = configs["prometheus.yml"]["scrape_configs"]
        self.assertEqual(scrape["metrics_path"], "/metrics")
        self.assertEqual(scrape["static_configs"][0]["targets"], ["keymind-api:8788"])
        source = configs["grafana/provisioning/datasources/prometheus.yml"]["datasources"][0]
        dashboard = self.folder / "grafana/dashboards/keymind-overview.json"
        panels = json.loads(dashboard.read_text(encoding="utf-8"))["panels"]
        self.assertTrue(all(p["datasource"]["uid"] == source["uid"] for p in panels))
        expressions = " ".join(t["expr"] for p in panels for t in p["targets"])
        for signal in (
            "http_requests", "histogram_quantile(0.50", "histogram_quantile(0.95",
            "harness_rejects", "fallback", "llm_tokens", "llm_cost", "voice_backpressure",
        ):
            self.assertIn(signal, expressions)


class V3IndexTests(unittest.TestCase):
    def test_filtered_queries_use_composite_indexes_on_copy(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "catalog_v3.db"
            built = Path(tmp) / "indexed.db"
            with closing(sqlite3.connect(source)) as db:
                db.executescript("""
                    CREATE TABLE product_versions(version_id TEXT, category TEXT, price_min_fen INTEGER);
                    CREATE TABLE version_attributes(
                        version_id TEXT, canonical_key TEXT, value_norm_str TEXT, value_norm_num REAL
                    );
                    INSERT INTO product_versions VALUES
                        ('K1', 'keyboard', 20000), ('K2', 'keyboard', 70000), ('S1', 'switch', 100);
                    INSERT INTO version_attributes VALUES
                        ('K1', 'connectivity', 'tri_mode', NULL), ('K2', 'connectivity', 'wired_only', NULL),
                        ('K1', 'layout_pct', NULL, 75), ('K2', 'layout_pct', NULL, 98);
                """)
            original = source.read_bytes()
            report = audit_v3_indexes(source, copy_to=built, iterations=2)
            self.assertTrue(report["ok"], report)
            self.assertEqual(len(report["recommendations"]), 3)
            self.assertEqual(len(report["after"]), 3)
            for before, after in zip(report["before"], report["after"], strict=True):
                self.assertFalse(before["indexed"])
                self.assertTrue(after["indexed"])
                self.assertRegex(" ".join(after["plan"]), r"SEARCH .* USING (COVERING )?INDEX ")
                self.assertNotIn("SCAN ", " ".join(after["plan"]))
                self.assertEqual((before["rows"], after["rows"]), (1, 1))
                self.assertGreaterEqual(after["mean_ms"], 0)
            self.assertEqual(audit_v3_indexes(built, iterations=1)["recommendations"], [])
            with self.assertRaises(FileExistsError):
                audit_v3_indexes(source, copy_to=source, iterations=1)
            self.assertEqual(source.read_bytes(), original)

    def test_v3_schema_reuses_price_index_and_defaults_to_dry_run(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "catalog_v3.db"
            with closing(sqlite3.connect(source)) as db:
                db.executescript(DDL)
            original = source.read_bytes()
            report = audit_v3_indexes(source, iterations=1)
            self.assertTrue(report["ok"], report)
            self.assertIsNone(report["copy"])
            self.assertEqual(len(report["recommendations"]), 2)
            self.assertTrue(all("version_attributes" in sql for sql in report["recommendations"]))
            self.assertEqual(source.read_bytes(), original)


class MixedLoadTests(unittest.IsolatedAsyncioTestCase):
    async def test_asgi_traffic_mix_and_percentiles(self):
        score = await mixed_load.run_load(in_process=True, concurrency=5, duration=5, max_requests=10)
        json.dumps(score, allow_nan=False)
        self.assertEqual(score["requests"], 10)
        self.assertEqual(score["route_counts"], {
            "/api/v1/catalog/browse": 7,
            "/api/v1/catalog/preview": 2,
            "/api/v1/knowledge/lookup": 1,
        })
        self.assertEqual(score["status_counts"], {"200": 10})
        self.assertEqual((score["rate_limited_429"], score["error_rate"]), (0, 0))
        self.assertGreater(score["qps"], 0)
        self.assertGreaterEqual(score["p50_ms"], 0)
        self.assertLessEqual(score["p50_ms"], score["p95_ms"])
        self.assertLessEqual(score["p95_ms"], score["p99_ms"])

    async def test_custom_weights_and_rate_limited_requests(self):
        with patch.object(mixed_load, "offline_app", return_value=Response(status_code=429)):
            score = await mixed_load.run_load(
                in_process=True, concurrency=20, max_requests=4, weights=(0, 1, 0),
            )
        self.assertEqual(score["route_counts"], {"/api/v1/catalog/preview": 4})
        self.assertEqual(score["status_counts"], {"429": 4})
        self.assertEqual((score["rate_limited_429"], score["error_rate"]), (4, 1))
        with self.assertRaises(ValueError):
            await mixed_load.run_load(in_process=True, weights=(0, 0, 0))


class FaultDrillTests(unittest.TestCase):
    def test_drill_evidence_and_recovery_times(self):
        report = fault_drill.run_drills()
        self.assertTrue(report["passed"], report)
        rows = {row["name"]: row for row in report["drills"]}
        self.assertEqual(set(rows), {"llm_500", "redis_restart", "snapshot_rollback"})
        self.assertTrue(rows["llm_500"]["circuit_open"])
        self.assertEqual(rows["llm_500"]["fallback_max_fen"], 50000)
        self.assertTrue(rows["llm_500"]["upstream_recovered"])
        self.assertEqual(rows["redis_restart"]["probe_statuses"], [200, 503, 200])
        self.assertTrue(rows["redis_restart"]["marker_recovered"])
        snapshot = rows["snapshot_rollback"]
        self.assertTrue(snapshot["sha256_rejected"])
        self.assertEqual((snapshot["current"], snapshot["corruption"]), ("before", 0))
        self.assertGreater(snapshot["files_verified"], 0)
        markdown = fault_drill.render_markdown(json.loads(json.dumps(report, allow_nan=False)))
        self.assertIn("MTTR", markdown)
        for name, row in rows.items():
            self.assertTrue(row["passed"])
            self.assertGreaterEqual(row["mttr_ms"], 0)
            self.assertLessEqual(row["mttr_ms"], row["target_ms"])
            self.assertIn(f'| {name} | {row["mttr_ms"]} |', markdown)
