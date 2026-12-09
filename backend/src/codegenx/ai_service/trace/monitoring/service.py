"""监控查询用例：状态派生、会话池合并与 VO 组装。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import asyncpg

from codegenx.ai_service.trace.schema import (
    MonitorAllSessionQueryRequest,
    MonitorLlmDailyStat,
    MonitorLlmDailyStats,
    MonitorPoolStatsVO,
    MonitorSessionListItemVO,
    MonitorSessionListVO,
    MonitorSessionQueryRequest,
    MonitorSessionSummary,
    MonitorToolDailyStat,
    MonitorToolDailyStats,
    MonitorTurnSummary,
    TurnSpanNode,
    TurnSpanTree,
)
from shared.exceptions.error_code import ErrorCode
from shared.exceptions.throw_utils import ThrowUtils
from shared.schema.common import PageData
from shared.utils.pagination import build_page, normalize_page, page_offset

from .repository import MonitorRepository


@dataclass(frozen=True)
class _PoolSession:
    """会话池快照投影，仅保留合并检索需要的字段。"""

    session_id: str
    app_id: str
    user_id: str
    status: str
    pending_requests: int
    last_activity_at: str | None
    idle_seconds: int


class MonitorService:
    """telemetry 派生查询与运行中会话池的组合用例。"""

    def __init__(self) -> None:
        self._repository = MonitorRepository()

    async def list_sessions(self, query: MonitorSessionQueryRequest) -> PageData[MonitorSessionSummary]:
        page_num, page_size = normalize_page(query.page_num, query.page_size)
        # 分页归一化写回请求对象，repository 只按该对象取检索条件与分页
        query.page_num, query.page_size = page_num, page_size
        total, rows, stat_rows = await self._repository.list_sessions(query)
        stats = self._stats_by_session(stat_rows)
        records = [self._map_session(row, stats.get(row["session_id"], {})) for row in rows]
        return build_page(records, total, page_num, page_size)

    async def get_session_detail(self, session_id: str) -> list[MonitorTurnSummary]:
        """返回会话下轮次列表；会话不存在或为空直接报 404。"""
        normalized = str(session_id or "").strip()
        if not normalized:
            ThrowUtils.throw(ErrorCode.NOT_FOUND_ERROR, "session not found")
        session, turn_rows, stat_rows, message_rows = await self._repository.get_session_detail_data(normalized)
        if session is None:
            ThrowUtils.throw(ErrorCode.NOT_FOUND_ERROR, "session not found")
        stat = self._stats_by_trace(stat_rows)
        user_inputs = self._match_user_inputs(turn_rows, message_rows)
        return [
            self._map_turn_row(row, stat.get(row["trace_id"], {}), user_inputs.get(row["trace_id"], ""))
            for row in turn_rows
        ]

    async def get_turn_spans(self, session_id: str, turn_id: str) -> TurnSpanTree:
        trace, spans = await self._repository.get_turn_spans_data(session_id, turn_id)
        if trace is None:
            ThrowUtils.throw(ErrorCode.NOT_FOUND_ERROR, "turn not found")
        started_at = trace["started_at"]
        nodes = [
            TurnSpanNode(
                span_id=span["span_id"],
                parentSpanId=span["parent_span_id"] or "",
                opType=span["op_type"] or "",
                name=span["name"] or "",
                seq=int(span["seq"] or 0),
                status=span["status"] or "ok",
                error=span["error"],
                durationMs=float(span["duration_ms"] or 0),
                offsetMs=round((span["started_at"] - started_at).total_seconds() * 1000, 1) if started_at else 0.0,
            )
            for span in spans
        ]
        return TurnSpanTree(
            totalDurationMs=float(trace["duration_ms"] or 0),
            spanCount=len(nodes),
            spans=nodes,
        )

    async def get_tool_daily_stats(self, days: int = 7) -> MonitorToolDailyStats:
        days = max(1, min(int(days or 7), 30))
        dates, rows = await self._repository.get_tool_daily_stats(days)
        return MonitorToolDailyStats(
            dates=dates,
            records=[
                MonitorToolDailyStat(
                    tool_name=row["tool_name"] or "unknown",
                    date=row["day"],
                    total=int(row["total"] or 0),
                    success=int(row["success_count"] or 0),
                    failure=int(row["failure_count"] or 0),
                )
                for row in rows
            ],
        )

    async def get_llm_daily_stats(self, days: int = 7) -> MonitorLlmDailyStats:
        days = max(1, min(int(days or 7), 30))
        dates, rows = await self._repository.get_llm_daily_stats(days)
        return MonitorLlmDailyStats(
            dates=dates,
            records=[
                MonitorLlmDailyStat(
                    model_name=row["model_name"] or "unknown",
                    date=row["day"],
                    total=int(row["total"] or 0),
                    success=int(row["success_count"] or 0),
                    failure=int(row["failure_count"] or 0),
                )
                for row in rows
            ],
        )

    async def get_session_pool(self) -> MonitorPoolStatsVO:
        max_sessions, sessions = await self._snapshot_pool()
        return MonitorPoolStatsVO(
            total_sessions=len(sessions),
            running_sessions=sum(item.status == "running" for item in sessions),
            idle_sessions=sum(item.status == "idle" for item in sessions),
            pending_requests=sum(item.pending_requests for item in sessions),
            max_sessions=max_sessions,
        )

    async def list_all_sessions(self, query: MonitorAllSessionQueryRequest) -> MonitorSessionListVO:
        """合并池内会话与历史 trace，按状态和活跃时间排序后分页。"""
        _, pool_sessions = await self._snapshot_pool()
        pool_map = {item.session_id: item for item in pool_sessions}
        history = await self.list_sessions(
            MonitorSessionQueryRequest(
                page_num=1,
                page_size=2000,
                app_id=query.app_id,
                user_id=query.user_id,
                session_id=query.session_id,
            )
        )
        merged: dict[str, MonitorSessionListItemVO] = {}
        for record in history.records:
            pool = pool_map.get(record.session_id)
            merged[record.session_id] = MonitorSessionListItemVO(
                session_id=record.session_id,
                app_id=record.app_id,
                user_id=record.user_id,
                status=pool.status if pool is not None else "closed",
                inPool=pool is not None,
                totalTurns=record.total_turns,
                lastActivityAt=(pool.last_activity_at if pool else None)
                or (record.updated_at.isoformat() if record.updated_at else None),
                idleSeconds=pool.idle_seconds if pool else 0,
                pendingRequests=pool.pending_requests if pool else 0,
            )
        for session_id, pool in pool_map.items():
            if session_id not in merged:
                merged[session_id] = MonitorSessionListItemVO(
                    session_id=session_id,
                    app_id=pool.app_id,
                    user_id=pool.user_id,
                    status=pool.status,
                    inPool=True,
                    totalTurns=0,
                    lastActivityAt=pool.last_activity_at,
                    idleSeconds=pool.idle_seconds,
                    pendingRequests=pool.pending_requests,
                )
        rows = list(merged.values())
        if query.app_id:
            rows = [row for row in rows if query.app_id in row.app_id]
        if query.user_id:
            rows = [row for row in rows if query.user_id in row.user_id]
        if query.session_id:
            rows = [row for row in rows if query.session_id in row.session_id]
        if query.status:
            rows = [row for row in rows if row.status == query.status]
        rows.sort(key=lambda row: str(row.last_activity_at or ""), reverse=True)
        priority = {"running": 0, "idle": 1, "closed": 2}
        rows.sort(key=lambda row: priority.get(row.status, 3))
        page_num, page_size = normalize_page(query.page_num, query.page_size)
        total = len(rows)
        start = page_offset(page_num, page_size)
        return MonitorSessionListVO(
            records=rows[start : start + page_size],
            page_number=page_num,
            page_size=page_size,
            total_page=(total + page_size - 1) // page_size,
            total_row=total,
        )

    @staticmethod
    async def _snapshot_pool() -> tuple[int, list[_PoolSession]]:
        from codegenx.ai_service.system_app import get_app

        pool = get_app().session_pool
        rows = await pool.snapshot()
        sessions = [
            _PoolSession(
                session_id=str(row.get("sessionId") or ""),
                app_id=str(row.get("appId") or ""),
                user_id=str(row.get("userId") or ""),
                status=str(row.get("status") or "idle"),
                pending_requests=int(row.get("pendingRequests") or 0),
                last_activity_at=row.get("lastActivityAt"),
                idle_seconds=int(row.get("idleSeconds") or 0),
            )
            for row in rows
        ]
        return pool.max_sessions, sessions

    @staticmethod
    def _stats_by_session(rows: list[asyncpg.Record]) -> dict[str, dict[str, Any]]:
        return {
            row["session_id"]: {
                "tool_calls": int(row["tool_calls"] or 0),
                "tool_errors": int(row["tool_errors"] or 0),
                "llm_latency": float(row["llm_latency"] or 0),
            }
            for row in rows
        }

    @staticmethod
    def _stats_by_trace(rows: list[asyncpg.Record]) -> dict[str, dict[str, Any]]:
        return {
            row["trace_id"]: {
                "tool_calls": int(row["tool_calls"] or 0),
                "tool_errors": int(row["tool_errors"] or 0),
                "llm_latency": float(row["llm_latency"] or 0),
            }
            for row in rows
        }

    @staticmethod
    def _map_session(row: asyncpg.Record, stat: dict[str, Any]) -> MonitorSessionSummary:
        status = "running" if row["is_running"] else ("success" if row["all_success"] else "error")
        return MonitorSessionSummary(
            session_id=row["session_id"],
            app_id=str(row["app_id"] or "main"),
            user_id=str(row["user_id"] or ""),
            status=status,
            totalTurns=int(row["total_turns"] or 0),
            totalToolCalls=int(stat.get("tool_calls", 0)),
            totalErrors=int(stat.get("tool_errors", 0)),
            avgLlmLatencyMs=float(stat.get("llm_latency", 0.0)),
            startedAt=row["started_at"],
            durationMs=int((row["updated_at"] - row["started_at"]).total_seconds() * 1000) if row["started_at"] else 0,
            updatedAt=row["updated_at"],
        )

    @staticmethod
    def _match_user_inputs(
        turns: list[asyncpg.Record],
        messages: list[asyncpg.Record],
    ) -> dict[str, str]:
        ordered_turns = sorted((turn for turn in turns if turn["started_at"]), key=lambda row: row["started_at"])
        ordered_messages = sorted(
            (message for message in messages if message["created_at"]),
            key=lambda row: row["created_at"],
        )
        result: dict[str, str] = {}
        index = 0
        for turn in ordered_turns:
            picked = ""
            while index < len(ordered_messages) and ordered_messages[index]["created_at"] <= turn["started_at"]:
                picked = ordered_messages[index]["text"] or ""
                index += 1
            result[turn["trace_id"]] = " ".join(picked.split())[:500]
        return result

    @staticmethod
    def _map_turn_row(row: asyncpg.Record, stat: dict[str, Any], user_input: str = "") -> MonitorTurnSummary:
        return MonitorTurnSummary(
            trace_id=row["trace_id"],
            turn_id=row["turn_id"] or "",
            turnNumber=int(row["turn_number"] or 0),
            status=row["status"] or "running",
            llmLatencyMs=int(stat.get("llm_latency", 0.0)),
            errorCount=int(stat.get("tool_errors", 0)),
            userInput=user_input,
            startedAt=row["started_at"],
            durationMs=int(row["duration_ms"] or 0),
        )


_MONITOR_SERVICE: MonitorService | None = None


def get_monitor_service() -> MonitorService:
    global _MONITOR_SERVICE
    if _MONITOR_SERVICE is None:
        _MONITOR_SERVICE = MonitorService()
    return _MONITOR_SERVICE
