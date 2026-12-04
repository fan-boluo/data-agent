"""trace 跨子域公共 API：链路记录、上下文读取、指标模块与链路读取用例。"""
from . import metrics, recording, spans
from .recording import (
    SpanHandler,
    add_turn_tags,
    background_trace,
    context,
    current_app_id,
    record_tool_semantics,
    report_context_usage,
    session_end,
    session_start,
    start_span,
    turn_end,
    turn_error,
    turn_start,
)
from .recording.context import get_current_agent, get_current_parent, get_turn_binding
from .spans import (
    ToolCallDTO,
    ToolSemanticDTO,
    TraceDetailDTO,
    TraceSpanDTO,
    TraceStatsDTO,
    get_trace_detail,
    get_trace_stats,
    latest_tool_calls,
    list_tool_calls,
    trace_exists,
)

__all__ = [
    "context", "spans", "metrics", "recording",
    "start_span", "SpanHandler", "add_turn_tags", "report_context_usage", "current_app_id",
    "record_tool_semantics", "get_current_agent", "get_current_parent", "get_turn_binding",
    "turn_start", "turn_end", "turn_error", "session_start", "session_end", "background_trace",
    "trace_exists", "get_trace_detail", "get_trace_stats", "list_tool_calls",
    "latest_tool_calls",
    "TraceSpanDTO", "ToolSemanticDTO", "TraceDetailDTO", "TraceStatsDTO", "ToolCallDTO",
]
