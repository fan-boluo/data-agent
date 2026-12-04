"""trace 链路读取用例：spans / tool_semantics / trace 指标的跨域公共 API。"""

from __future__ import annotations

from typing import Any

from codegenx.ai_service.trace.spans import repository as trace_repo
from codegenx.ai_service.trace.spans.dto import (
    ToolCallDTO,
    ToolSemanticDTO,
    TraceDetailDTO,
    TraceSpanDTO,
    TraceStatsDTO,
)


async def trace_exists(trace_id: str) -> bool:
    """trace 是否已落库（重放后轮询判定）。"""
    return await trace_repo.exists(trace_id)


async def get_trace_detail(trace_id: str) -> TraceDetailDTO:
    """单 trace 明细（span 骨架 + 工具语义），无 trace 返回空集。"""
    spans, semantics = await trace_repo.detail(trace_id)
    return TraceDetailDTO(
        spans=[
            TraceSpanDTO(
                span_id=s.span_id,
                parent_span_id=s.parent_span_id,
                op_type=s.op_type,
                name=s.name,
                agent=s.agent,
                seq=s.seq,
                status=s.status,
                error=s.error,
                duration_ms=s.duration_ms,
                started_at=s.started_at,
                input=s.input,
                output=s.output,
                attributes=s.attributes,
            )
            for s in spans
        ],
        semantics=[
            ToolSemanticDTO(
                tool_call_id=s.tool_call_id,
                trace_id=s.trace_id,
                span_id=s.span_id,
                tool_name=s.tool_name,
                success=s.success,
                tool_args=s.tool_args,
                tool_result=s.tool_result,
                created_at=s.created_at,
            )
            for s in semantics
        ],
    )


async def get_trace_stats(trace_id: str) -> TraceStatsDTO:
    """trace 派生指标（决策步数/工具调用与失败数/上下文占用/耗时）。"""
    steps, tool_calls, tool_failures, context_usage, duration_ms = await trace_repo.stats(trace_id)
    return TraceStatsDTO(
        steps=steps,
        tool_calls=tool_calls,
        tool_failures=tool_failures,
        context_usage=context_usage,
        duration_ms=duration_ms,
    )


async def list_tool_calls(trace_id: str, tool_name: str) -> list[ToolCallDTO]:
    """单 trace 内指定工具的调用序列（时序）。"""
    return [
        ToolCallDTO(tool_args=args, success=success)
        for args, success in await trace_repo.tool_calls(trace_id, tool_name)
    ]


async def latest_tool_calls(trace_ids: list[str], tool_name: str) -> dict[str, Any]:
    """各 trace 指定工具最后一次调用的原始入参。"""
    return await trace_repo.latest_tool_calls(trace_ids, tool_name)
