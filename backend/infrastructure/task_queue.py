"""可确认的 Redis FIFO 与只依赖 AsyncQueue 的异步消费者。"""

import asyncio
import json
import logging
import math
from collections.abc import Awaitable, Callable, Mapping
from copy import deepcopy
from dataclasses import asdict
from functools import wraps

from backend.domain.ports import AsyncQueue, QueueJob

Handler = Callable[[QueueJob], Awaitable[None]]


def _redis_io(operation):
    """在适配器边界转换断连异常，消费者无需导入 Redis。"""
    @wraps(operation)
    async def call(*args, **kwargs):
        from redis.exceptions import ConnectionError as Disconnected, TimeoutError as TimedOut

        try:
            return await operation(*args, **kwargs)
        except (Disconnected, TimedOut) as exc:
            raise ConnectionError("队列连接不可用") from exc

    return call


_MOVE = """
local id = redis.call('LPOP', KEYS[1])
if id then redis.call('RPUSH', KEYS[2], id) end
return id
"""


class RedisAsyncQueue:
    """传入 redis.asyncio 客户端。两条列表只移动 ID，原始负载保留到确认。"""

    def __init__(self, client, *, block_s: float = 0, prefix: str = "keymind:queue"):
        if not math.isfinite(block_s) or block_s < 0:
            raise ValueError("队列等待时间无效")
        self._client = client
        self._legacy = False
        self._block_s = block_s
        self._pending = prefix + ":pending"
        self._processing = prefix + ":processing"
        self._jobs = prefix + ":job:"
        self._dlq = prefix + ":dlq"

    @_redis_io
    async def enqueue(self, job: QueueJob) -> None:
        key = self._jobs + job.jobId
        data = json.dumps(asdict(job), ensure_ascii=False, allow_nan=False)

        async def insert(pipe):
            if await pipe.exists(key):
                raise ValueError("重复的任务编号")
            pipe.multi()
            pipe.set(key, data)
            pipe.rpush(self._pending, job.jobId)

        # 同一个 ID 的入队与确认互斥，不同任务不争用全局 WATCH。
        await self._client.transaction(insert, key)

    @_redis_io
    async def dequeue(self) -> QueueJob | None:
        job_id = await self._move()
        if job_id is None:
            return None
        if isinstance(job_id, bytes):
            job_id = job_id.decode()
        data = await self._client.get(self._jobs + job_id)
        if data is None:
            raise KeyError(job_id)
        return QueueJob(**json.loads(data))

    async def _move(self):
        from redis.exceptions import ResponseError

        keys = self._pending, self._processing
        if not self._legacy:
            try:
                if self._block_s:
                    return await self._client.blmove(*keys, self._block_s, "LEFT", "RIGHT")
                return await self._client.lmove(*keys, "LEFT", "RIGHT")
            except ResponseError as exc:
                if "unknown command" not in str(exc).lower():
                    raise
                self._legacy = True
        loop = asyncio.get_running_loop()
        end = loop.time() + self._block_s
        while True:
            job_id = await self._client.eval(_MOVE, 2, *keys)
            remaining = end - loop.time()
            if job_id is not None or remaining <= 0:
                return job_id
            await asyncio.sleep(min(0.05, remaining))

    async def ack(self, job_id: str) -> None:
        await self._finish(job_id, None)

    @_redis_io
    async def size(self) -> int:
        return await self._client.llen(self._pending)

    async def dead_letter(self, job_id: str, reason: str = "") -> None:
        await self._finish(job_id, reason)

    @_redis_io
    async def _finish(self, job_id: str, reason: str | None) -> None:
        key = self._jobs + job_id

        async def finish(pipe):
            if await pipe.lpos(self._processing, job_id) is None:
                raise KeyError(job_id)
            if reason is not None:
                data = await pipe.get(key)
                if data is None:
                    raise KeyError(job_id)
                job = json.loads(data)
            pipe.multi()
            if reason is not None:
                pipe.rpush(self._dlq, json.dumps({"job": job, "reason": reason}, ensure_ascii=False))
            pipe.lrem(self._processing, 1, job_id)
            pipe.delete(key)

        await self._client.transaction(finish, key)

    @_redis_io
    async def recover_processing(self) -> int:
        """仅在所有消费者停止后执行。崩溃时未确认的任务按原顺序回到队首。"""
        count = 0
        from redis.exceptions import ResponseError

        keys = self._processing, self._pending
        while not self._legacy:
            try:
                if await self._client.lmove(*keys, "RIGHT", "LEFT") is None:
                    return count
                count += 1
            except ResponseError as exc:
                if "unknown command" not in str(exc).lower():
                    raise
                self._legacy = True
        while await self._client.rpoplpush(*keys) is not None:
            count += 1
        return count


class TaskWorker:
    """固定数量的消费者。原地重试，完成前不确认，处理器须能容忍重复投递。"""

    def __init__(
        self,
        queue: AsyncQueue,
        handlers: Mapping[str, Handler] | None = None,
        *,
        concurrency: int = 1,
        max_retries: int = 2,
        poll_s: float = 0.1,
        retry_s: float = 0.2,
        handler_timeout_s: float = 15,
    ):
        if type(concurrency) is not int or concurrency < 1:
            raise ValueError("并发数无效")
        if type(max_retries) is not int or max_retries < 0:
            raise ValueError("重试次数无效")
        if not math.isfinite(poll_s) or poll_s <= 0 or not math.isfinite(retry_s) or retry_s < 0:
            raise ValueError("等待时间无效")
        if not math.isfinite(handler_timeout_s) or handler_timeout_s <= 0:
            raise ValueError("处理时限无效")
        self._queue = queue
        self._handlers = dict(handlers or {})
        self._concurrency = concurrency
        self._max_retries = max_retries
        self._poll_s = poll_s
        self._retry_s = retry_s
        self._handler_timeout_s = handler_timeout_s
        self._stop = asyncio.Event()

    def register(self, kind: str, handler: Handler) -> None:
        self._handlers[kind] = handler

    def stop(self) -> None:
        """停止领取新任务，调用方等待 run() 返回即可完成排空。"""
        self._stop.set()

    async def run_once(self) -> bool:
        job = await self._queue.dequeue()
        if job is None:
            return False
        handler = self._handlers.get(job.kind)
        if handler is None:
            await self._queue.dead_letter(job.jobId, "未注册处理器")
            return True
        for attempt in range(self._max_retries + 1):
            try:
                async with asyncio.timeout(self._handler_timeout_s):
                    await handler(deepcopy(job))
            except Exception as exc:
                if attempt == self._max_retries:
                    # 异常文本可能携带用户输入或凭据，死信仅保留类别。
                    await self._queue.dead_letter(job.jobId, type(exc).__name__)
                    break
                await asyncio.sleep(self._retry_s)
            else:
                await self._queue.ack(job.jobId)
                break
        return True

    async def _consume(self) -> None:
        while not self._stop.is_set():
            delay = self._poll_s
            try:
                if await self.run_once():
                    continue
            except (ConnectionError, TimeoutError):
                # ACK 结果可能未知，不重复执行处理器，也不中断其他消费者。
                logging.getLogger(__name__).warning("队列暂时不可达，未确认任务待停机核对")
                delay = max(delay, self._retry_s)
            try:
                await asyncio.wait_for(self._stop.wait(), delay)
            except TimeoutError:
                pass

    async def run(self) -> None:
        async with asyncio.TaskGroup() as group:
            for _ in range(self._concurrency):
                group.create_task(self._consume())
