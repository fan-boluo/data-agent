"""telemetry 后台写入器：有界队列、攒批重试、可观测刷新与幂等关闭。"""

from __future__ import annotations

import asyncio
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

from codegenx.ai_service.trace import metrics as trace_metrics
from codegenx.ai_service.trace.spans import repository as trace_repo
from codegenx.ai_service.trace.spans.dto import (
    RecordingDTO,
    SpanDTO,
    ToolSemanticDTO,
    TraceDTO,
)
from codegenx.ai_service.utils.config import config
from shared import log


@dataclass(frozen=True, slots=True)
class FlushResult:
    """一次刷新范围内的新增写入结果；失败与未落库均不算成功。"""

    written: int = 0
    failed: int = 0
    remaining: int = 0
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.failed == 0 and self.remaining == 0 and not self.timed_out


class TraceWriter:
    """单 worker 顺序写入；业务线程只承担有界入队，不等待数据库。"""

    def __init__(
        self,
        repository: Any | None = None,
        *,
        batch_size: int | None = None,
        queue_size: int | None = None,
        batch_interval_seconds: float | None = None,
        retry_delay_seconds: float | None = None,
    ) -> None:
        # 参数默认取 config.trace，仅测试/特殊场景显式覆盖
        cfg = config.trace
        # 默认用 spans.repository 模块（其 write_batch 即写入实现），注入点保持对象形状
        self._repository = repository if repository is not None else trace_repo
        self._batch_size = max(1, int(batch_size if batch_size is not None else cfg.flush_batch_size))
        self._batch_interval_seconds = max(
            0.0,
            float(batch_interval_seconds if batch_interval_seconds is not None else cfg.flush_interval_seconds),
        )
        self._retry_delay_seconds = max(
            0.0,
            float(retry_delay_seconds if retry_delay_seconds is not None else cfg.retry_delay_seconds),
        )
        self._queue: asyncio.Queue[RecordingDTO] = asyncio.Queue(
            maxsize=max(1, int(queue_size if queue_size is not None else cfg.queue_size)),
        )
        self._worker: asyncio.Task[None] | None = None
        self._accepted = 0
        self._settled = 0
        self._failed = 0
        self._dropped = 0
        self._closed = False
        self._flush_waiters: list[tuple[int, asyncio.Future[None]]] = []
        self._close_lock = asyncio.Lock()
        self._close_result: FlushResult | None = None

    @property
    def pending(self) -> int:
        return self._accepted - self._settled

    @property
    def dropped(self) -> int:
        return self._dropped

    def enqueue_trace(self, record: TraceDTO) -> bool:
        return self._enqueue(record)

    def enqueue_span(self, record: SpanDTO) -> bool:
        return self._enqueue(record)

    def enqueue_tool_semantics(self, record: ToolSemanticDTO) -> bool:
        return self._enqueue(record)

    def _enqueue(self, record: RecordingDTO) -> bool:
        if self._closed:
            self._drop("writer 已关闭")
            return False
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self._drop("无运行中的事件循环")
            return False
        try:
            self._queue.put_nowait(record)
        except asyncio.QueueFull:
            self._drop("队列已满")
            return False
        self._accepted += 1
        if self._worker is None or self._worker.done():
            self._worker = loop.create_task(self._run())
            self._worker.add_done_callback(self._log_worker_failure)
        return True

    def _drop(self, reason: str) -> None:
        self._dropped += 1
        trace_metrics.recording_rows_total.labels(outcome="dropped").inc()
        # 持续背压时限制日志量，同时保留累计丢弃数。
        if self._dropped == 1 or self._dropped % 100 == 0:
            log.warning("trace 写入丢弃（{}），累计 {} 行", reason, self._dropped)

    @staticmethod
    def _log_worker_failure(task: asyncio.Task[None]) -> None:
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            log.error("trace 后台 worker 异常退出: {}", exc)

    async def _run(self) -> None:
        """首条阻塞等待，在配置的时间窗口内攒批。"""
        while True:
            batch = [await self._queue.get()]
            deadline = asyncio.get_running_loop().time() + self._batch_interval_seconds
            while len(batch) < self._batch_size:
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    break
                try:
                    batch.append(await asyncio.wait_for(self._queue.get(), remaining))
                except TimeoutError:
                    break
            failed = await self._write_with_retry(batch)
            self._settled += len(batch)
            self._failed += failed
            self._notify_flush_waiters()

    async def _write_with_retry(self, batch: list[RecordingDTO]) -> int:
        """失败重试一次；最终失败计入结果，绝不伪装成已写入。"""
        for attempt in (1, 2):
            try:
                await self._repository.write_batch(batch)
            except Exception as exc:
                if attempt == 1:
                    log.warning("trace 落库失败，重试 {} 行: {}", len(batch), exc)
                    if self._retry_delay_seconds > 0:
                        await asyncio.sleep(self._retry_delay_seconds)
                else:
                    log.error("trace 落库失败，丢弃 {} 行: {}", len(batch), exc)
                    trace_metrics.recording_rows_total.labels(outcome="failed").inc(len(batch))
                    return len(batch)
            else:
                trace_metrics.recording_rows_total.labels(outcome="written").inc(len(batch))
                return 0
        return 0

    def _notify_flush_waiters(self) -> None:
        for target, future in list(self._flush_waiters):
            if self._settled >= target and not future.done():
                future.set_result(None)

    async def flush(self, timeout: float = 5.0) -> FlushResult:
        """只等待调用前已接受的水位，之后的新写入不延长本次刷新。"""
        target = self._accepted
        baseline_settled = self._settled
        baseline_failed = self._failed
        timed_out = False
        if self._settled < target:
            future = asyncio.get_running_loop().create_future()
            waiter = (target, future)
            self._flush_waiters.append(waiter)
            try:
                await asyncio.wait_for(future, max(0.0, timeout))
            except TimeoutError:
                timed_out = True
            finally:
                if waiter in self._flush_waiters:
                    self._flush_waiters.remove(waiter)
        settled = min(self._settled, target)
        failed = self._failed - baseline_failed
        return FlushResult(
            written=max(0, settled - baseline_settled - failed),
            failed=failed,
            remaining=target - settled,
            timed_out=timed_out,
        )

    async def close(self, timeout: float = 10.0) -> FlushResult:
        """停止接收新记录，限时排空后取消 worker；重复关闭返回同一结果。"""
        async with self._close_lock:
            if self._close_result is not None:
                return self._close_result
            self._closed = True
            result = await self.flush(timeout)
            if self._worker is not None and not self._worker.done():
                self._worker.cancel()
                with suppress(asyncio.CancelledError):
                    await self._worker
            # close 返回进程关闭时的累计失败，避免此前失败被空刷新掩盖。
            self._close_result = FlushResult(
                written=result.written,
                failed=self._failed,
                remaining=result.remaining,
                timed_out=result.timed_out,
            )
            return self._close_result
