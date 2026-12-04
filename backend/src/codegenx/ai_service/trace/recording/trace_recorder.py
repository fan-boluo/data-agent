"""链路记录组件：turn/session 生命周期、主动 span 与后台链路写入。

进程生命周期跟随 SystemApp：async_before_stop 收口内存记录，并在 PG 连接池
释放前关闭后台写入器。对外用例由 service.py 以模块函数暴露。
"""

from __future__ import annotations

import asyncio
import sys
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from codegenx.ai_service.component import BaseComponent, ComponentType, SystemApp
from codegenx.ai_service.trace import metrics as trace_metrics
from codegenx.ai_service.trace.spans.dto import SpanDTO, ToolSemanticDTO, TraceDTO
from codegenx.ai_service.utils.config import config
from shared import log

from . import context as trace_context
from .payload import build_tool_payload
from .span_handler import NOOP_SPAN, SpanHandler
from .turn_buffer import TurnBuffer
from .writer import TraceWriter


def _utc(ts: float | None = None) -> datetime:
    return datetime.fromtimestamp(ts if ts is not None else time.time(), tz=UTC)


class TraceRecorder(BaseComponent):
    """链路记录组件：进程级单实例，内存 record 表 + 异步写入器。"""

    name = ComponentType.TRACE_RECORDER

    def __init__(self, system_app: SystemApp | None = None, *, writer: TraceWriter | None = None) -> None:
        BaseComponent.__init__(self, system_app)
        # 同会话请求串行，dispatch_agent 子代理共用同一 record。
        self._records: dict[str, dict[str, TurnBuffer]] = {}
        self._writer = writer or TraceWriter()

    def init_app(self, system_app: SystemApp) -> None:
        self.system_app = system_app

    # ── 进程生命周期：由 SystemApp 逆序广播 ─────────────────────────────────

    async def async_before_stop(self) -> None:
        """收口全部未完成链路，并等待写入器排空后关闭（必须在 PG 释放前执行）。"""
        for session_id in list(self._records):
            for record in (self._records.pop(session_id, None) or {}).values():
                try:
                    self._close_record(record, status="stopped")
                except Exception as exc:  # noqa: BLE001 — 单条收口失败仍继续关闭队列
                    log.error("trace 关闭收口异常: {}", exc)
        result = await self._writer.close(timeout=config.trace.shutdown_timeout_seconds)
        if not result.ok:
            log.warning(
                "trace 关闭未完全落库: failed={} remaining={}",
                result.failed,
                result.remaining,
            )

    # ── turn / session 生命周期 ────────────────────────────────────────────

    def turn_start(self, session: Any, turn: Any) -> None:
        """建立 running 根记录、turn span 与 contextvars 绑定。"""
        try:
            if not config.trace.enabled or session is None:
                return
            trace_id = session.trace_id or session.request_id
            if not trace_id:
                return
            started = float(getattr(turn, "started_at", 0) or time.time())
            record = TurnBuffer(
                trace_row=TraceDTO(
                    trace_id=trace_id,
                    session_id=session.session_id,
                    app_id=session.app_id,
                    user_id=session.user_id,
                    event="qa",
                    started_at=_utc(started),
                ),
                turn_span=SpanDTO(
                    span_id=uuid.uuid4().hex,
                    trace_id=trace_id,
                    session_id=session.session_id,
                    turn_id=session.request_id,
                    op_type="turn",
                    name="turn",
                    agent=session.agent_name,
                    started_at=_utc(started),
                ),
            )
            self._records.setdefault(session.session_id, {})[trace_id] = record
            # 先让运行中的根记录可查询，终态在 turn_end 以新快照 upsert。
            self._writer.enqueue_trace(record.trace_row)
            # 在线问答以 chat_messages 为输入真相源，llm span 不重复内联 messages。
            record.binding_token = trace_context.set_turn_binding(
                trace_context.TurnBinding(
                    session_id=session.session_id,
                    trace_id=trace_id,
                    turn_id=session.request_id,
                    turn_span_id=record.turn_span.span_id,
                    inline_input=False,
                )
            )
        except Exception as exc:  # noqa: BLE001 — 观测故障只降级
            log.error("trace turn_start 异常: {}", exc)

    def turn_end(self, session: Any, turn: Any) -> None:
        """收口 turn：派生聚合、落队、复位绑定并喂入指标。"""
        try:
            if not config.trace.enabled or session is None:
                return
            record = self._pop_record(session.session_id, session.trace_id or session.request_id)
            if record is None:
                return
            state = getattr(turn, "state", None)
            status = str(getattr(state, "value", state) or "completed").lower()
            duration = self._close_record(
                record,
                status=status,
                error=str(getattr(turn, "error_text", "") or ""),
                finished_at=float(getattr(turn, "finished_at", 0) or time.time()),
            )
            trace_metrics.feed_turn_end(app_id=record.app_id, status=status, duration_ms=duration)
        except Exception as exc:  # noqa: BLE001 — 观测故障只降级
            log.error("trace turn_end 异常: {}", exc)

    def turn_error(self, session: Any, error: Any) -> None:
        try:
            if not config.trace.enabled:
                return
            if session is not None:
                trace_metrics.feed_error(
                    app_id=str(getattr(session, "app_id", "") or "main"),
                    scope="turn",
                )
            record = self._record_for_session(session)
            if record is None:
                return
            if isinstance(error, (list, tuple)):
                error = "; ".join(str(item) for item in error)
            if error:
                record.track_error(str(error))
        except Exception as exc:  # noqa: BLE001 — 观测故障只降级
            log.error("trace turn_error 异常: {}", exc)

    def session_start(self, session: Any) -> None:
        try:
            if not config.trace.enabled or session is None:
                return
            trace_metrics.feed_session_start()
        except Exception as exc:  # noqa: BLE001 — 观测故障只降级
            log.error("trace session_start 异常: {}", exc)

    async def session_end(self, session: Any) -> None:
        """会话关闭时收口本 session 的 record，只等待当前写入水位。"""
        try:
            if not config.trace.enabled or session is None:
                return
            trace_metrics.feed_session_end()
            trace_metrics.get_streak_tracker().cleanup_session(session.session_id)
            for record in (self._records.pop(session.session_id, None) or {}).values():
                self._close_record(record, status="stopped")
            result = await self._writer.flush(timeout=config.trace.flush_timeout_seconds)
            if not result.ok:
                log.warning(
                    "trace session flush 未完全落库: written={} failed={} remaining={}",
                    result.written,
                    result.failed,
                    result.remaining,
                )
        except Exception as exc:  # noqa: BLE001 — 观测故障只降级
            log.error("trace session_end 异常: {}", exc)

    # ── 主动埋点 ──────────────────────────────────────────────────────────

    @asynccontextmanager
    async def start_span(
        self,
        op_type: str,
        name: str,
        *,
        root: bool = False,
        attributes: dict[str, Any] | None = None,
        input_data: Any = None,
    ) -> AsyncIterator[SpanHandler]:
        """主动埋点入口；无 turn 绑定或停用时为 no-op。"""
        binding = trace_context.get_turn_binding()
        record = self._record_for_binding(binding) if config.trace.enabled else None
        if record is None or binding is None:
            yield NOOP_SPAN
            return
        handle = SpanHandler.start(
            record,
            binding,
            op_type=op_type,
            name=name,
            root=root,
            attributes=attributes,
            input_data=input_data,
        )
        try:
            yield handle
        except (GeneratorExit, asyncio.CancelledError):
            # 停止或取消是链路中断，不计为 span 失败。
            raise
        except BaseException as exc:
            handle.set_status(ok=False, error=str(exc) or type(exc).__name__)
            raise
        finally:
            try:
                span = handle.close()
            except Exception as close_exc:  # noqa: BLE001 — 收口绝不影响业务
                log.error("span 收口异常: {}", close_exc)
                span = None
            if span is not None:
                self._settle_span(record, span)

    @asynccontextmanager
    async def background_trace(
        self,
        trigger: str,
        *,
        session_id: str,
        app_id: str,
        user_id: str = "",
        note: str = "",
        trigger_event: str = "turn_end",
    ) -> AsyncIterator[TurnBuffer | None]:
        """后台任务独立 root trace，业务异常透传且链路置为 failed。"""
        record: TurnBuffer | None = None
        try:
            if not config.trace.enabled or not session_id:
                yield None
                return
            trace_id = uuid.uuid4().hex
            started = time.time()
            record = TurnBuffer(
                trace_row=TraceDTO(
                    trace_id=trace_id,
                    session_id=session_id,
                    app_id=app_id or "main",
                    user_id=user_id,
                    event=trigger,
                    started_at=_utc(started),
                    tags={"note": note} if note else {},
                ),
                turn_span=SpanDTO(
                    span_id=uuid.uuid4().hex,
                    trace_id=trace_id,
                    session_id=session_id,
                    op_type=trigger_event,
                    name=trigger,
                    agent="background",
                    started_at=_utc(started),
                ),
            )
            self._records.setdefault(session_id, {})[trace_id] = record
            self._writer.enqueue_trace(record.trace_row)
            record.binding_token = trace_context.set_turn_binding(
                trace_context.TurnBinding(
                    session_id=session_id,
                    trace_id=trace_id,
                    turn_id="",
                    turn_span_id=record.turn_span.span_id,
                    inline_input=True,
                )
            )
            yield record
        finally:
            if record is not None:
                try:
                    self._pop_record(record.session_id, record.trace_id)
                    status = "failed" if sys.exc_info()[0] is not None else "completed"
                    self._close_record(record, status=status)
                except Exception as exc:  # noqa: BLE001 — 观测故障只降级
                    log.error("trace background_trace 收口异常: {}", exc)

    def report_context_usage(self, context_usage: float, *, compressed: bool) -> None:
        """记录 turn 最大上下文占用，并更新连续越界指标。"""
        if not isinstance(context_usage, (int, float)):
            return
        record = self._record_for_binding(trace_context.get_turn_binding())
        if record is None or not config.trace.enabled:
            return
        record.track_context_usage(float(context_usage))
        trace_metrics.get_streak_tracker().track_context_breach(
            session_id=record.session_id,
            token_usage=float(context_usage),
            is_compress=compressed,
        )

    def add_turn_tags(self, **tags: Any) -> None:
        record = self._record_for_binding(trace_context.get_turn_binding())
        if record is not None and tags:
            record.add_tags(tags)

    def current_app_id(self) -> str:
        """当前 turn 的 app_id；无绑定或晚归后台任务归属 system。"""
        record = self._record_for_binding(trace_context.get_turn_binding())
        return "system" if record is None else str(record.app_id or "main")

    def record_tool_semantics(
        self,
        *,
        tool_call_id: str,
        trace_id: str,
        span_id: str | None,
        tool_name: str,
        success: bool,
        tool_args: dict[str, Any],
        tool_result: dict[str, Any],
    ) -> None:
        """工具语义统一执行内容开关、截断标记与批量落库。"""
        try:
            if not config.trace.enabled or not trace_id:
                return
            tool_args, tool_result = build_tool_payload(tool_args, tool_result)
            self._writer.enqueue_tool_semantics(
                ToolSemanticDTO(
                    tool_call_id=tool_call_id,
                    trace_id=trace_id,
                    span_id=span_id,
                    tool_name=tool_name,
                    success=success,
                    tool_args=tool_args,
                    tool_result=tool_result,
                    created_at=_utc(),
                )
            )
        except Exception as exc:  # noqa: BLE001 — 观测故障只降级
            log.warning("tool_semantics 记录失败: {}", exc)

    # ── 内部：record 注册表与收口 ─────────────────────────────────────────

    def _record_for_session(self, session: Any) -> TurnBuffer | None:
        if session is None:
            return None
        return self._record_for_trace(
            session.session_id,
            session.trace_id or session.request_id,
        )

    def _record_for_binding(self, binding: trace_context.TurnBinding | None) -> TurnBuffer | None:
        if binding is None:
            return None
        return self._record_for_trace(binding.session_id, binding.trace_id)

    def _record_for_trace(self, session_id: str, trace_id: str) -> TurnBuffer | None:
        return (self._records.get(session_id) or {}).get(trace_id)

    def _pop_record(self, session_id: str, trace_id: str) -> TurnBuffer | None:
        session_records = self._records.get(session_id)
        if not session_records:
            return None
        record = session_records.pop(trace_id, None)
        if not session_records:
            self._records.pop(session_id, None)
        return record

    def _is_live(self, record: TurnBuffer) -> bool:
        return self._record_for_trace(record.session_id, record.trace_id) is record

    def _settle_span(self, record: TurnBuffer, span: SpanDTO) -> None:
        """turn 已收口时直接落队，避免后台任务晚归 span 丢失。"""
        if self._is_live(record):
            record.append(span)
        else:
            self._writer.enqueue_span(span)

    def _close_record(
        self,
        record: TurnBuffer,
        *,
        status: str,
        error: str = "",
        finished_at: float | None = None,
    ) -> float:
        """生成终态快照并入队，返回耗时毫秒。"""
        duration = record.finish(status=status, error=error, finished_at=finished_at)
        record.settle(self._writer)
        trace_context.reset_turn_binding(record.binding_token)
        return duration
