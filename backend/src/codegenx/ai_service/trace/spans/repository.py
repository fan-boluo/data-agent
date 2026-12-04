"""telemetry trace 三张表的数据访问：评测只读查询 + recording 批量写入。

读取侧（eval 消费）：exists / detail / stats / tool_calls / latest_tool_calls
写入侧（后台写入器调用）：write_batch（单事务批量 upsert，自持短事务）
"""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from db.postgres.orm_session import session_scope
from db.postgres.tables import telemetry as m

from .dto import RecordingDTO, SpanDTO, ToolSemanticDTO, TraceDTO

# ── 写入侧：批量 upsert ────────────────────────────────────────────────────


def _jsonable(value: Any) -> Any:
    """JSONB 绑定只接受可序列化对象，非标准类型降级为字符串。"""
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def _prepare_rows(
    records: list[RecordingDTO],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """同批 upsert 主键只保留最后快照，避免 PG 单语句重复更新同一行。"""
    trace_records: dict[str, TraceDTO] = {}
    span_records: list[SpanDTO] = []
    semantic_records: dict[str, ToolSemanticDTO] = {}
    for record in records:
        if isinstance(record, TraceDTO):
            trace_records[record.trace_id] = record
        elif isinstance(record, SpanDTO):
            span_records.append(record)
        else:
            semantic_records[record.tool_call_id] = record

    trace_rows: list[dict[str, Any]] = []
    for record in trace_records.values():
        row = asdict(record)
        row["tags"] = _jsonable(record.tags)
        trace_rows.append(row)
    span_rows: list[dict[str, Any]] = []
    for record in span_records:
        row = asdict(record)
        row.update(
            input=_jsonable(record.input),
            output=_jsonable(record.output),
            attributes=_jsonable(record.attributes),
        )
        span_rows.append(row)
    semantic_rows: list[dict[str, Any]] = []
    for record in semantic_records.values():
        row = asdict(record)
        row.update(
            tool_args=_jsonable(record.tool_args),
            tool_result=_jsonable(record.tool_result),
        )
        semantic_rows.append(row)
    return trace_rows, span_rows, semantic_rows


async def write_batch(records: list[RecordingDTO]) -> None:
    """单事务批量写入：trace upsert / span 幂等插入 / tool_semantics upsert。"""
    traces, spans, semantics = _prepare_rows(records)
    async with session_scope() as session:
        if traces:
            await session.execute(_upsert_traces(traces))
        if spans:
            await session.execute(_insert_spans(spans))
        if semantics:
            await session.execute(_upsert_semantics(semantics))


def _upsert_traces(rows: list[dict[str, Any]]) -> Any:
    stmt = pg_insert(m.Trace).values(rows)
    return stmt.on_conflict_do_update(
        index_elements=["trace_id"],
        set_={
            "status": stmt.excluded.status,
            "error": stmt.excluded.error,
            "total_tokens": stmt.excluded.total_tokens,
            "model": stmt.excluded.model,
            "prompt_tokens": stmt.excluded.prompt_tokens,
            "completion_tokens": stmt.excluded.completion_tokens,
            "duration_ms": stmt.excluded.duration_ms,
            "ended_at": stmt.excluded.ended_at,
            "tags": stmt.excluded.tags,
        },
    )


def _insert_spans(rows: list[dict[str, Any]]) -> Any:
    return (
        pg_insert(m.TraceSpan)
        .values(rows)
        .on_conflict_do_nothing(
            index_elements=["span_id"],
        )
    )


def _upsert_semantics(rows: list[dict[str, Any]]) -> Any:
    stmt = pg_insert(m.ToolSemantic).values(rows)
    return stmt.on_conflict_do_update(
        index_elements=["tool_call_id"],
        set_={
            "span_id": stmt.excluded.span_id,
            "success": stmt.excluded.success,
            "tool_args": stmt.excluded.tool_args,
            "tool_result": stmt.excluded.tool_result,
        },
    )


# ── 读取侧：评测消费查询 ────────────────────────────────────────────────────


async def exists(trace_id: str) -> bool:
    """trace 是否已落库（重放后轮询用，trace 异步 flush）。"""
    if not trace_id:
        return False
    async with session_scope() as session:
        return await session.get(m.Trace, trace_id) is not None


async def detail(trace_id: str) -> tuple[list[m.TraceSpan], list[m.ToolSemantic]]:
    """单 trace 明细实体：span 骨架（按 seq/开始时间）+ 工具语义（按创建时间）。"""
    if not trace_id:
        return [], []
    async with session_scope() as session:
        spans = (
            await session.scalars(
                select(m.TraceSpan)
                .where(m.TraceSpan.trace_id == trace_id)
                .order_by(m.TraceSpan.seq, m.TraceSpan.started_at)
            )
        ).all()
        semantics = (
            await session.scalars(
                select(m.ToolSemantic).where(m.ToolSemantic.trace_id == trace_id).order_by(m.ToolSemantic.created_at)
            )
        ).all()
    return list(spans), list(semantics)


async def stats(trace_id: str) -> tuple[int, int, int, float, float]:
    """从 trace 派生：决策步数、工具调用/失败数、上下文占用、耗时。"""
    if not trace_id:
        return 0, 0, 0, 0.0, 0.0
    async with session_scope() as session:
        trace = await session.get(m.Trace, trace_id)
        if trace is None:
            return 0, 0, 0, 0.0, 0.0
        steps = (
            await session.scalar(
                select(func.count())
                .select_from(m.TraceSpan)
                .where(m.TraceSpan.trace_id == trace_id, m.TraceSpan.op_type == "llm")
            )
            or 0
        )
        failures = (
            await session.scalar(
                select(func.count())
                .select_from(m.TraceSpan)
                .where(m.TraceSpan.trace_id == trace_id, m.TraceSpan.op_type == "tool", m.TraceSpan.status == "error")
            )
            or 0
        )
        tags = trace.tags or {}
        return (
            int(steps),
            int(tags.get("tool_calls") or 0),
            int(failures),
            float(tags.get("context_usage") or 0),
            float(trace.duration_ms or 0),
        )


async def tool_calls(trace_id: str, tool_name: str) -> list[tuple[Any, bool]]:
    """单 trace 内指定工具的调用序列（时序），返回 (tool_args, success)。"""
    if not trace_id:
        return []
    stmt = (
        select(m.ToolSemantic.tool_args, m.ToolSemantic.success)
        .where(m.ToolSemantic.trace_id == trace_id, m.ToolSemantic.tool_name == tool_name)
        .order_by(m.ToolSemantic.created_at)
    )
    async with session_scope() as session:
        rows = (await session.execute(stmt)).all()
    return [(args, bool(success)) for args, success in rows]


async def latest_tool_calls(trace_ids: list[str], tool_name: str) -> dict[str, Any]:
    """各 trace 指定工具最后一次调用的入参（DISTINCT ON + created_at DESC）。"""
    ids = [trace_id for trace_id in trace_ids if trace_id]
    if not ids:
        return {}
    stmt = (
        select(m.ToolSemantic.trace_id, m.ToolSemantic.tool_args)
        .where(m.ToolSemantic.trace_id.in_(ids), m.ToolSemantic.tool_name == tool_name)
        .order_by(m.ToolSemantic.trace_id, m.ToolSemantic.created_at.desc())
        .distinct(m.ToolSemantic.trace_id)
    )
    async with session_scope() as session:
        rows = (await session.execute(stmt)).all()
    return {trace_id: args for trace_id, args in rows}
