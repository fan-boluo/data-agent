"""监控查询仓储：telemetry 聚合与关联查询保留 asyncpg 裸 SQL。"""

from __future__ import annotations

from typing import Any

import asyncpg

from codegenx.ai_service.trace.schema import MonitorSessionQueryRequest
from db.postgres.postgres_client import get_pool
from shared import log
from shared.utils.pagination import page_offset

_TOOL_OPS = ("tool", "retrieval")


class MonitorRepository:
    """telemetry 只读查询，每次用例获取并释放连接。"""

    async def _acquire(self) -> asyncpg.Connection:
        pool = await get_pool()
        return await pool.acquire()

    async def _release(self, conn: asyncpg.Connection) -> None:
        try:
            await (await get_pool()).release(conn)
        except Exception as exc:
            log.warning("释放 PG 连接异常: {}", exc)

    async def list_sessions(
        self,
        query: MonitorSessionQueryRequest,
    ) -> tuple[int, list[asyncpg.Record], list[asyncpg.Record]]:
        # 检索条件已由 service 归一化（含分页），此处只按请求对象取参
        where, params = self._session_filters(query)
        conn = await self._acquire()
        try:
            total = await conn.fetchval(
                f"SELECT COUNT(*) FROM (SELECT 1 FROM telemetry.traces GROUP BY session_id {where}) _s",
                *params,
            )
            rows = await conn.fetch(
                f"""
                SELECT session_id,
                       (array_agg(app_id ORDER BY started_at DESC))[1] AS app_id,
                       (array_agg(user_id ORDER BY started_at DESC))[1] AS user_id,
                       bool_or(status = 'running') AS is_running,
                       bool_and(status IN ('completed','stopped')) AS all_success,
                       COUNT(*) FILTER (WHERE event = 'qa') AS total_turns,
                       MIN(started_at) AS started_at,
                       MAX(COALESCE(ended_at, started_at)) AS updated_at
                FROM telemetry.traces
                GROUP BY session_id
                {where}
                ORDER BY updated_at DESC
                LIMIT ${len(params) + 1} OFFSET ${len(params) + 2}
                """,
                *params,
                query.page_size,
                page_offset(query.page_num, query.page_size),
            )
            stats = await self._span_stats_by_session(conn, [row["session_id"] for row in rows])
            return int(total or 0), rows, stats
        finally:
            await self._release(conn)

    async def get_session_detail_data(
        self,
        session_id: str,
    ) -> tuple[
        asyncpg.Record | None,
        list[asyncpg.Record],
        list[asyncpg.Record],
        list[asyncpg.Record],
    ]:
        conn = await self._acquire()
        try:
            session = await conn.fetchrow(
                "SELECT 1 FROM telemetry.traces WHERE session_id = $1 LIMIT 1",
                session_id,
            )
            if session is None:
                return None, [], [], []
            turns = await conn.fetch(
                """
                SELECT trace_id, trace_id AS turn_id, status, started_at, duration_ms,
                       ROW_NUMBER() OVER (ORDER BY started_at) AS turn_number
                FROM telemetry.traces
                WHERE session_id = $1 AND event = 'qa' ORDER BY started_at DESC LIMIT 100
                """,
                session_id,
            )
            # turn 级统计按 trace_id 聚合：一个会话多轮，会话级聚合会串轮
            stats = await self._span_stats_by_trace(conn, session_id)
            messages = await conn.fetch(
                """
                SELECT content->>'content' AS text, created_at
                FROM agent.chat_message
                WHERE session_id = $1 AND role = 'user'
                  AND created_at >= COALESCE(
                      (SELECT MIN(started_at) - interval '1 day' FROM telemetry.traces WHERE session_id = $1),
                      now() - interval '1 day')
                ORDER BY created_at
                """,
                session_id,
            )
            return session, turns, stats, messages
        finally:
            await self._release(conn)

    async def get_turn_spans_data(
        self,
        session_id: str,
        turn_id: str,
    ) -> tuple[asyncpg.Record | None, list[asyncpg.Record]]:
        conn = await self._acquire()
        try:
            # 仅取瀑布图需要的列，session_id/turn_id 由调用方持有，不再重复查询
            trace = await conn.fetchrow(
                "SELECT trace_id, started_at, duration_ms "
                "FROM telemetry.traces WHERE session_id = $1 AND trace_id = $2 LIMIT 1",
                session_id,
                turn_id,
            )
            if trace is None:
                return None, []
            # 只取前端瀑布图渲染需要的列，避免大字段 input/output 走网络
            spans = await conn.fetch(
                """
                SELECT span_id, parent_span_id, op_type, name, seq,
                       status, error, started_at, duration_ms
                FROM telemetry.trace_spans
                WHERE trace_id = $1 ORDER BY seq
                """,
                trace["trace_id"],
            )
            return trace, spans
        finally:
            await self._release(conn)

    async def get_tool_daily_stats(self, days: int) -> tuple[list[str], list[asyncpg.Record]]:
        conn = await self._acquire()
        try:
            dates = await self._fetch_day_axis(conn, days)
            rows = await conn.fetch(
                """
                SELECT tool_name,
                       to_char(date_trunc('day', created_at AT TIME ZONE 'Asia/Shanghai'),
                               'YYYY-MM-DD') AS day,
                       COUNT(*)::int AS total,
                       COUNT(*) FILTER (WHERE success)::int AS success_count,
                       COUNT(*) FILTER (WHERE NOT success)::int AS failure_count
                FROM telemetry.tool_semantics
                WHERE created_at >= (date_trunc('day', now() AT TIME ZONE 'Asia/Shanghai')
                                     - make_interval(days => $1::int - 1)) AT TIME ZONE 'Asia/Shanghai'
                GROUP BY 1, 2
                ORDER BY 2 DESC, 3 DESC, 1
                """,
                days,
            )
            return dates, rows
        finally:
            await self._release(conn)

    async def get_llm_daily_stats(self, days: int) -> tuple[list[str], list[asyncpg.Record]]:
        conn = await self._acquire()
        try:
            dates = await self._fetch_day_axis(conn, days)
            rows = await conn.fetch(
                """
                SELECT COALESCE(NULLIF(attributes->>'model', ''), 'unknown') AS model_name,
                       to_char(date_trunc('day', started_at AT TIME ZONE 'Asia/Shanghai'),
                               'YYYY-MM-DD') AS day,
                       COUNT(*)::int AS total,
                       COUNT(*) FILTER (WHERE status = 'ok')::int AS success_count,
                       COUNT(*) FILTER (WHERE status <> 'ok')::int AS failure_count
                FROM telemetry.trace_spans
                WHERE op_type = 'llm'
                  AND started_at >= (date_trunc('day', now() AT TIME ZONE 'Asia/Shanghai')
                                     - make_interval(days => $1::int - 1)) AT TIME ZONE 'Asia/Shanghai'
                GROUP BY 1, 2
                ORDER BY 2 DESC, 3 DESC, 1
                """,
                days,
            )
            return dates, rows
        finally:
            await self._release(conn)

    @staticmethod
    async def _fetch_day_axis(conn: asyncpg.Connection, days: int) -> list[str]:
        rows = await conn.fetch(
            """
            SELECT to_char(d::date, 'YYYY-MM-DD') AS day
            FROM generate_series(
                (now() AT TIME ZONE 'Asia/Shanghai')::date - ($1::int - 1),
                (now() AT TIME ZONE 'Asia/Shanghai')::date,
                interval '1 day'
            ) AS d
            """,
            days,
        )
        return [row["day"] for row in rows]

    @staticmethod
    async def _span_stats_by_session(
        conn: asyncpg.Connection,
        session_ids: list[str],
    ) -> list[asyncpg.Record]:
        if not session_ids:
            return []
        return await conn.fetch(
            """
            SELECT session_id,
                   COUNT(*) FILTER (WHERE op_type = ANY($2::text[])) AS tool_calls,
                   COUNT(*) FILTER (WHERE op_type = ANY($2::text[]) AND status = 'error') AS tool_errors,
                   COALESCE(AVG(duration_ms) FILTER (WHERE op_type = 'llm'), 0) AS llm_latency
            FROM telemetry.trace_spans
            WHERE session_id = ANY($1::text[])
            GROUP BY session_id
            """,
            session_ids,
            list(_TOOL_OPS),
        )

    @staticmethod
    async def _span_stats_by_trace(
        conn: asyncpg.Connection,
        session_id: str,
    ) -> list[asyncpg.Record]:
        """按 trace_id 聚合单轮的工具调用/错误/LLM 时延（Turn 链路表用）。"""
        return await conn.fetch(
            """
            SELECT trace_id,
                   COUNT(*) FILTER (WHERE op_type = ANY($2::text[])) AS tool_calls,
                   COUNT(*) FILTER (WHERE op_type = ANY($2::text[]) AND status = 'error') AS tool_errors,
                   COALESCE(AVG(duration_ms) FILTER (WHERE op_type = 'llm'), 0) AS llm_latency
            FROM telemetry.trace_spans
            WHERE session_id = $1
            GROUP BY trace_id
            """,
            session_id,
            list(_TOOL_OPS),
        )

    @staticmethod
    def _session_filters(query: MonitorSessionQueryRequest) -> tuple[str, list[Any]]:
        """按会话聚合后过滤：status/app_id/user_id/trace_id 用 bool_* 判组内是否存在。"""
        clauses: list[str] = []
        params: list[Any] = []
        if query.status:
            clauses.append(
                "bool_or(status = 'running')" if query.status == "running" else "bool_and(status <> 'running')"
            )
        if query.app_id:
            clauses.append(f"bool_or(app_id = ${len(params) + 1})")
            params.append(query.app_id)
        if query.user_id:
            clauses.append(f"bool_or(user_id = ${len(params) + 1})")
            params.append(query.user_id)
        if query.session_id:
            clauses.append(f"session_id LIKE ${len(params) + 1}")
            params.append(f"%{query.session_id}%")
        if query.trace_id:
            clauses.append(f"bool_or(trace_id LIKE ${len(params) + 1})")
            params.append(f"%{query.trace_id}%")
        return (f"HAVING {' AND '.join(clauses)}" if clauses else "", params)
