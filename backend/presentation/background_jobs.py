"""反馈审计仅传递编号和类别，原始反馈留在业务存储。"""

import asyncio
import logging
from contextlib import asynccontextmanager
from uuid import uuid4

from backend.domain.ports import QueueJob
from backend.infrastructure.task_queue import TaskWorker
from backend.infrastructure.telemetry import default_telemetry

logger = logging.getLogger(__name__)
_KIND = "feedback_audit"


async def enqueue_feedback(queue, request, revision):
    payload = request.model_dump(include={"submissionId", "versionId", "kind"})
    payload["catalogRevision"] = revision
    try:
        async with asyncio.timeout(1):
            await queue.enqueue(QueueJob(uuid4().hex, _KIND, payload))
    except Exception:
        logger.warning("反馈审计入队失败，已保留原反馈")


@asynccontextmanager
async def consume_feedback(ports, telemetry):
    if ports is None:
        yield
        return
    sink = telemetry or default_telemetry()

    async def audit(job):
        sink.inc_counter("keymind_queue_jobs_total", {"kind": _KIND, "status": "ok"})

    worker = TaskWorker(ports.queue, {_KIND: audit})

    stop = asyncio.Event()

    async def consume():
        while not stop.is_set():
            try:
                if await worker.run_once():
                    continue
                delay = 0.1
            except Exception:
                logger.warning("反馈审计消费失败，稍后重试")
                delay = 1
            try:
                await asyncio.wait_for(stop.wait(), delay)
            except TimeoutError:
                pass

    task = asyncio.create_task(consume())
    try:
        yield
    finally:
        stop.set()
        try:
            async with asyncio.timeout(4):
                await task
                for _ in range(100):
                    if not await worker.run_once():
                        break
        except Exception:
            logger.warning("反馈审计排空未完成，待核对队列")
