"""telemetry trace 三张表（traces / trace_spans / tool_semantics）的 DTO 真源。

写入侧（recording → 后台写入器）与读取侧（评测展示）共用本模块，避免两份重复定义：
  - TraceDTO / SpanDTO / ToolSemanticDTO：可写的持久化记录快照
  - RecordingDTO：写入器队列元素的联合类型
  - TraceSpanDTO / TraceDetailDTO / TraceStatsDTO / ToolCallDTO：评测只读展示契约
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

# ── 写入侧：持久化记录快照 ──────────────────────────────────────────────────


@dataclass(slots=True)
class TraceDTO:
    """telemetry.traces 的一次写入记录。"""

    trace_id: str
    session_id: str
    app_id: str
    user_id: str
    event: str
    started_at: datetime
    status: str = "running"
    error: str | None = None
    total_tokens: int = 0
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    duration_ms: float | None = None
    ended_at: datetime | None = None
    tags: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class SpanDTO:
    """telemetry.trace_spans 的一次写入记录。"""

    span_id: str
    trace_id: str
    session_id: str
    op_type: str
    name: str
    started_at: datetime
    parent_span_id: str | None = None
    turn_id: str | None = None
    agent: str = ""
    seq: int = 0
    duration_ms: float | None = None
    status: str = "ok"
    error: str | None = None
    input: Any = None
    output: Any = None
    attributes: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ToolSemanticDTO:
    """telemetry.tool_semantics 的一次写入/读取记录（写入与展示共用）。"""

    tool_call_id: str
    trace_id: str
    tool_name: str
    success: bool
    tool_args: dict[str, Any]
    tool_result: dict[str, Any]
    created_at: datetime
    span_id: str | None = None


RecordingDTO = TraceDTO | SpanDTO | ToolSemanticDTO


# ── 读取侧：评测展示契约 ────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class TraceSpanDTO:
    """span 骨架（外部 trace payload 原样字段，供评测详情展示）。"""

    span_id: str
    parent_span_id: str | None
    op_type: str
    name: str
    agent: str
    seq: int
    status: str
    error: str | None
    duration_ms: float | None
    started_at: datetime | None
    input: Any
    output: Any
    attributes: Any


@dataclass(frozen=True, slots=True)
class TraceDetailDTO:
    """单 trace 明细：span 骨架 + 工具语义。"""

    spans: list[TraceSpanDTO]
    semantics: list[ToolSemanticDTO]


@dataclass(frozen=True, slots=True)
class TraceStatsDTO:
    """trace 派生指标：决策步数、工具调用/失败数、上下文占用、耗时。"""

    steps: int
    tool_calls: int
    tool_failures: int
    context_usage: float
    duration_ms: float


@dataclass(frozen=True, slots=True)
class ToolCallDTO:
    """单次工具调用的原始入参与执行结果状态。"""

    tool_args: Any
    success: bool
