"""每轮一个调度器。ASR revision 全轮递增，自动预览不推进手改版本。"""

import asyncio
import re
from contextlib import aclosing
from dataclasses import dataclass, replace
from time import perf_counter

from .parsers import (
    SemanticError,
    SemanticParser,
    SemanticResult,
    merge,
    reconcile,
    usage,
)

_FILLERS = re.compile(r"[\s，,。！？!、…嗯呃啊哦唔]+|うん|然后(?:是)?|还有就是|帮我看一下|^帮我?$")
_UNSTABLE = re.compile(
    r"[\d零一二两三四五六七八九十百千万](?:元?以)?$|(?:不对|改到|改成|改为|取消|不要|先等等)$"
)
_CORRECTION = re.compile(r"不对|改到|改成|改为|取消|先等等")


def apply_patch(base, patch):
    return {k: v for k, v in (base | patch).items() if v is not None}


class Clock:
    def now(self):
        return perf_counter() * 1000

    async def sleep(self, seconds):
        await asyncio.sleep(seconds)


@dataclass
class Snapshot:
    text: str
    revision: int
    criteriaRevision: int
    final: bool
    arrived: float
    due: float
    fast: SemanticResult | None


class SkydiveSemanticScheduler:
    def __init__(
        self,
        parser: SemanticParser,
        *,
        baseCriteria=None,
        lockedFields=(),
        criteriaRevision=0,
        budget=2,
        debounce_ms=180,
        clock=None,
        on_result=None,
    ):
        self.parser = parser
        self.baseCriteria = dict(baseCriteria or {})
        self.lockedFields = set(lockedFields)
        self.criteriaRevision = criteriaRevision
        self.budget = budget
        self.debounce = debounce_ms
        self.clock = clock or Clock()
        self.on_result = on_result
        self.telemetry = dict(
            llmCalls=0,
            abortedCalls=0,
            ruleHits=0,
            staleDrops=0,
            coalesced=0,
            firstUsefulMs=None,
            firstSemanticMs=None,
            timeouts=0,
            finalToResultMs=None,
            **usage(),
        )
        self.errors = []
        self.result = self._confirmed = SemanticResult()
        self._start = None
        self._revision = -1
        self._segment = None
        self._closed = set()
        self._prefix = self._draft = ""
        self._prior_text = self._last_final = ""
        self._prior_result = self._confirmed
        self._spent = 0
        self._latest = self._pending = None
        self._worker = None
        self._inflight = False
        self._retired = set()

    @property
    def transcript(self):
        # 与站点 voice.ts 的整轮文本保持相同坐标系。
        return "，".join(part for part in (self._prefix, self._draft) if part)

    @property
    def criteria(self):
        return apply_patch(self.baseCriteria, self.result.criteria)

    def _abort(self):
        self._latest = self._pending = None
        task = self._worker
        if task and not task.done():
            if self._inflight:
                self.telemetry["abortedCalls"] += 1
            self._retired.add(task)
            task.cancel()
        self._worker = None
        self._inflight = False

    def barge_in(self):
        """外部起音/中止信号。已确认的条件保留，未定稿猜测撤回。"""
        self._abort()
        self.result = self._confirmed
        self._draft = ""

    def manual(self, changes):
        self._abort()
        self.criteriaRevision += 1
        self.lockedFields.update(changes)
        self.baseCriteria = apply_patch(self.baseCriteria, changes)

        def protect(result):
            return reconcile(
                self.parser.schema, self._unlocked(result), self.baseCriteria, self.lockedFields
            )

        self.result = protect(self.result)
        self._confirmed = protect(self._confirmed)
        self._prior_result = protect(self._prior_result)

    def _unlocked(self, result):
        return replace(
            result,
            criteria={k: v for k, v in result.criteria.items() if k not in self.lockedFields},
            highlights=[m for m in result.highlights if m["field"] not in self.lockedFields],
        )

    def _current(self, job):
        # 仅口头填充的增量不推进有效快照。被取消但忽略了 CancelledError 的客户端也无法写回。
        return job.revision == self._latest and job.criteriaRevision == self.criteriaRevision

    def _preview(self, fast):
        # B 等待复核时保留前段已经确认的推断。最终语义仍对整轮独立重算。
        if fast is None:
            return self._confirmed
        combined = merge(self._confirmed, fast, same_revision=False)
        preview = replace(combined, latencyMs=fast.latencyMs, ambiguities=fast.ambiguities)
        return reconcile(
            self.parser.schema, preview, self.baseCriteria, self.lockedFields, fast.criteria
        )

    def _publish(self, job, result, stage, complete):
        if not self._current(job):
            self.telemetry["staleDrops"] += 1
            return
        now = self.clock.now()
        self.result = self._unlocked(result)
        if self.result.criteria and self.telemetry["firstUsefulMs"] is None:
            self.telemetry["firstUsefulMs"] = round(now - self._start, 3)
        if job.final and complete:
            self._confirmed = self.result
            self.telemetry["finalToResultMs"] = round(now - job.arrived, 3)
        if self.on_result:
            self.on_result(job, self.result, stage, round(now - self._start, 3))

    async def submit(self, frame):
        """接收累计式帧。同步执行可选规则，最多让出一次事件循环，绝不等待网络。"""
        sid, rev, text, final = (frame[k] for k in ("segmentId", "revision", "text", "isFinal"))
        if rev <= self._revision:
            return
        if sid in self._closed:
            if sid != self._segment or not final or text == self._last_final:
                return
            # 当前段可能再下发修订版定稿。回到该段之前，重算全文，不重复拼接。
            self._abort()
            self._prefix = self._prior_text
            self.result = self._confirmed = self._prior_result
            self.telemetry["finalToResultMs"] = None
        now = self.clock.now()
        if self._start is None:
            self._start = now
        self._revision = rev
        new_segment = sid != self._segment
        if new_segment:
            if self._segment is not None:
                self._closed.add(self._segment)
            if self._draft:
                self.barge_in()
            self._segment = sid
            self._spent = 0
        previous = self._draft
        if not text.startswith(previous):
            # ASR 整段改写后，即使本帧还不稳定，也不能沿用已消失的词作为证据。
            self.result = self._confirmed
        self._draft = text
        full = self.transcript
        if final:
            self._prior_text, self._prior_result = self._prefix, self._confirmed
            self._last_final = text
            self._prefix, self._draft = full, ""
            self._closed.add(sid)
        if not _FILLERS.sub("", text):
            if _FILLERS.sub("", previous):
                self.barge_in()
                self._draft = "" if final else text
            return
        delta = text.removeprefix(previous)
        if not final and not _FILLERS.sub("", delta):
            return

        # 普通续说仅作废旧响应，既不中断调用也不排队。改口与有效定稿直接抢占。
        if not _FILLERS.sub("", previous) or final or _CORRECTION.search(delta):
            self._abort()
        elif self._pending:
            self.telemetry["coalesced"] += 1
        self._latest = self._pending = None
        if not final and _UNSTABLE.search(text.rstrip(" \t，。！？,.")):
            return

        fast, needed = self.parser.fast_path(full, self.lockedFields, self.baseCriteria)
        job = Snapshot(
            full,
            rev,
            self.criteriaRevision,
            final,
            now,
            now if final else now + self.debounce,
            fast,
        )
        self._latest = rev
        if final:
            self.telemetry["finalToResultMs"] = None
        if fast is not None:
            if fast.criteria:
                self.telemetry["ruleHits"] += 1
            if fast.criteria or fast.ambiguities or not needed:
                self._publish(job, self._preview(fast) if needed else fast, "rule", not needed)
        if needed and (final or self._spent < self.budget) and self._current(job):
            self._pending = job
            if not self._worker or self._worker.done():
                self._worker = asyncio.create_task(self._run())
            await asyncio.sleep(0)
        return fast

    async def _run(self):
        # 唯一等待槽同时承担尾沿防抖。醒来后重新读取它，绝不保留帧队列。
        owner = asyncio.current_task()
        while owner is self._worker and self._pending:
            job = self._pending
            remaining = job.due - self.clock.now()
            if remaining > 0:
                await self.clock.sleep(remaining / 1000)
                continue
            self._pending = None
            if not job.final:
                self._spent += 1
            self.telemetry["llmCalls"] += 1
            self._inflight = True
            origin = job.arrived if job.final else self.clock.now()
            latest = None
            tokens = usage()
            try:
                updates = self.parser.stream_semantic(
                    job.text,
                    dict(self.baseCriteria),
                    frozenset(self.lockedFields),
                    job.fast,
                    final=job.final,
                )
                async with aclosing(updates):
                    async for update in updates:
                        tokens = update.result.tokens
                        if not self._current(job):
                            self.telemetry["staleDrops"] += 1
                            break
                        if (
                            update.field in update.result.criteria
                            and self.telemetry["firstSemanticMs"] is None
                        ):
                            self.telemetry["firstSemanticMs"] = round(self.clock.now() - origin, 3)
                        if update.done:
                            self._publish(job, update.result, "semantic", True)
                        else:
                            latest = self._preview(update.result)
                            self._publish(job, latest, "semantic_stream", False)
            except SemanticError as error:
                tokens = error.tokens
                if self._current(job):
                    self.errors.append({"revision": job.revision, "reason": str(error)})
                    self.telemetry["timeouts"] += int(error.timeout)
                    # 只保留同一快照已通过的行、当前规则和前段定稿。失败不计成功延迟。
                    self._publish(job, latest or self._preview(job.fast), "fallback", False)
                    if job.final and self._current(job):
                        self._confirmed = self.result
                else:
                    self.telemetry["staleDrops"] += 1
            finally:
                if self._worker is owner:
                    self._inflight = False
            for key, count in tokens.items():
                self.telemetry[key] += count

    async def drain(self):
        tasks = self._retired | ({self._worker} if self._worker else set())
        for task in tasks:
            try:
                await task
            except asyncio.CancelledError:
                if not task.cancelled():
                    raise
        self._retired.clear()
        return self.result
