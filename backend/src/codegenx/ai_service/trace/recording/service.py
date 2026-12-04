"""链路记录公共用例：模块级函数委托给进程级 TraceRecorder 组件。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from codegenx.ai_service.component import SystemApp

from .span_handler import SpanHandler
from .trace_recorder import TraceRecorder
from .turn_buffer import TurnBuffer

# 进程级单实例：容器装配前首次调用即创建，注册后生命周期钩子生效
_recorder: TraceRecorder | None = None


def get_recorder() -> TraceRecorder:
    global _recorder
    if _recorder is None:
        _recorder = TraceRecorder()
    return _recorder


def initialize_trace_recording(system_app: SystemApp) -> TraceRecorder:
    """注册为 SystemApp 组件：关闭时由容器广播 async_before_stop。"""
    return system_app.register_instance(get_recorder())


def turn_start(session: Any, turn: Any) -> None:
    get_recorder().turn_start(session, turn)


def turn_end(session: Any, turn: Any) -> None:
    get_recorder().turn_end(session, turn)


def turn_error(session: Any, error: Any) -> None:
    get_recorder().turn_error(session, error)


def session_start(session: Any) -> None:
    get_recorder().session_start(session)


async def session_end(session: Any) -> None:
    await get_recorder().session_end(session)


@asynccontextmanager
async def start_span(
    op_type: str,
    name: str,
    *,
    root: bool = False,
    attributes: dict[str, Any] | None = None,
    input_data: Any = None,
) -> AsyncIterator[SpanHandler]:
    async with get_recorder().start_span(
        op_type,
        name,
        root=root,
        attributes=attributes,
        input_data=input_data,
    ) as handle:
        yield handle


@asynccontextmanager
async def background_trace(
    trigger: str,
    *,
    session_id: str,
    app_id: str,
    user_id: str = "",
    note: str = "",
    trigger_event: str = "turn_end",
) -> AsyncIterator[TurnBuffer | None]:
    async with get_recorder().background_trace(
        trigger,
        session_id=session_id,
        app_id=app_id,
        user_id=user_id,
        note=note,
        trigger_event=trigger_event,
    ) as record:
        yield record


def report_context_usage(context_usage: float, *, compressed: bool) -> None:
    get_recorder().report_context_usage(context_usage, compressed=compressed)


def add_turn_tags(**tags: Any) -> None:
    get_recorder().add_turn_tags(**tags)


def current_app_id() -> str:
    return get_recorder().current_app_id()


def record_tool_semantics(
    *,
    tool_call_id: str,
    trace_id: str,
    span_id: str | None,
    tool_name: str,
    success: bool,
    tool_args: dict[str, Any],
    tool_result: dict[str, Any],
) -> None:
    get_recorder().record_tool_semantics(
        tool_call_id=tool_call_id,
        trace_id=trace_id,
        span_id=span_id,
        tool_name=tool_name,
        success=success,
        tool_args=tool_args,
        tool_result=tool_result,
    )
