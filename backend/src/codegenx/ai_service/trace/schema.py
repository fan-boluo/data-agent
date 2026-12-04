"""trace 管理端入参与响应 VO，保持既有 camelCase API 契约。"""

from __future__ import annotations

from datetime import datetime

from pydantic import Field

from shared.schema.common import CamelBaseModel, PageRequest


class MonitorSessionQueryRequest(PageRequest):
    """历史 trace 会话检索条件。"""

    status: str | None = None
    app_id: str | None = Field(default=None, alias="appId")
    user_id: str | None = Field(default=None, alias="userId")
    session_id: str | None = Field(default=None, alias="sessionId")
    trace_id: str | None = Field(default=None, alias="traceId")


class MonitorAllSessionQueryRequest(PageRequest):
    """会话池与历史 trace 合并检索条件（trace 不参与合并过滤）。"""

    status: str | None = None
    app_id: str | None = Field(default=None, alias="appId")
    user_id: str | None = Field(default=None, alias="userId")
    session_id: str | None = Field(default=None, alias="sessionId")


class MonitorSessionSummary(CamelBaseModel):
    session_id: str = Field(alias="sessionId")
    app_id: str = Field(alias="appId")
    user_id: str = Field(default="", alias="userId")
    status: str = "running"
    total_turns: int = Field(default=0, alias="totalTurns")
    total_tool_calls: int = Field(default=0, alias="totalToolCalls")
    total_errors: int = Field(default=0, alias="totalErrors")
    avg_llm_latency_ms: float = Field(default=0, alias="avgLlmLatencyMs")
    started_at: datetime | None = Field(default=None, alias="startedAt")
    duration_ms: int = Field(default=0, alias="durationMs")
    # 仅用于会话池/历史合并排序，不对外返回
    updated_at: datetime | None = Field(default=None, alias="updatedAt", exclude=True)


class MonitorTurnSummary(CamelBaseModel):
    trace_id: str = Field(alias="traceId")
    turn_id: str = Field(alias="turnId")
    turn_number: int = Field(default=0, alias="turnNumber")
    status: str = "running"
    llm_latency_ms: int = Field(default=0, alias="llmLatencyMs")
    first_token_ms: int = Field(default=0, alias="firstTokenMs")
    error_count: int = Field(default=0, alias="errorCount")
    user_input: str = Field(default="", alias="userInput")
    started_at: datetime | None = Field(default=None, alias="startedAt")
    duration_ms: int = Field(default=0, alias="durationMs")


class MonitorCleanupTableResult(CamelBaseModel):
    table_name: str = Field(alias="tableName")
    status: str = "success"
    affected_rows: int = Field(default=0, alias="affectedRows")
    cutoff_at: datetime | None = Field(default=None, alias="cutoffAt")
    error_message: str = Field(default="", alias="errorMessage")


class MonitorCleanupSummary(CamelBaseModel):
    retention_days: int = Field(alias="retentionDays")
    dry_run: bool = Field(default=False, alias="dryRun")
    status: str = "success"
    deleted_rows: int = Field(default=0, alias="deletedRows")
    executed_at: datetime | None = Field(default=None, alias="executedAt")
    table_results: list[MonitorCleanupTableResult] = Field(default_factory=list, alias="tableResults")


class MonitorToolDailyStat(CamelBaseModel):
    tool_name: str = Field(alias="toolName")
    date: str = ""
    total: int = 0
    success: int = 0
    failure: int = 0


class MonitorToolDailyStats(CamelBaseModel):
    dates: list[str] = Field(default_factory=list)
    records: list[MonitorToolDailyStat] = Field(default_factory=list)


class MonitorLlmDailyStat(CamelBaseModel):
    model_name: str = Field(alias="modelName")
    date: str = ""
    total: int = 0
    success: int = 0
    failure: int = 0


class MonitorLlmDailyStats(CamelBaseModel):
    dates: list[str] = Field(default_factory=list)
    records: list[MonitorLlmDailyStat] = Field(default_factory=list)


class MonitorPoolStatsVO(CamelBaseModel):
    total_sessions: int = Field(alias="totalSessions")
    running_sessions: int = Field(alias="runningSessions")
    idle_sessions: int = Field(alias="idleSessions")
    pending_requests: int = Field(default=0, alias="pendingRequests")
    max_sessions: int = Field(alias="maxSessions")


class MonitorSessionListItemVO(CamelBaseModel):
    session_id: str = Field(alias="sessionId")
    app_id: str = Field(default="", alias="appId")
    user_id: str = Field(default="", alias="userId")
    status: str = "closed"
    in_pool: bool = Field(default=False, alias="inPool")
    total_turns: int = Field(default=0, alias="totalTurns")
    last_activity_at: str | None = Field(default=None, alias="lastActivityAt")
    idle_seconds: int = Field(default=0, alias="idleSeconds")
    pending_requests: int = Field(default=0, alias="pendingRequests")


class MonitorSessionListVO(CamelBaseModel):
    records: list[MonitorSessionListItemVO] = Field(default_factory=list)
    page_number: int = Field(alias="pageNumber")
    page_size: int = Field(alias="pageSize")
    total_page: int = Field(alias="totalPage")
    total_row: int = Field(alias="totalRow")


class TurnSpanNode(CamelBaseModel):
    span_id: str = Field(alias="spanId")
    parent_span_id: str = Field(default="", alias="parentSpanId")
    op_type: str = Field(default="", alias="opType")
    name: str = ""
    seq: int = 0
    status: str = "ok"
    error: str | None = None
    duration_ms: float = Field(default=0, alias="durationMs")
    offset_ms: float = Field(default=0, alias="offsetMs")


class TurnSpanTree(CamelBaseModel):
    total_duration_ms: float = Field(default=0, alias="totalDurationMs")
    span_count: int = Field(default=0, alias="spanCount")
    spans: list[TurnSpanNode] = Field(default_factory=list)
