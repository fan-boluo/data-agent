"""telemetry 清理仓储：保留期与孤儿 span 清理（SQLAlchemy）。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import delete, exists, func, select

from db.postgres.orm_session import session_scope
from db.postgres.tables import telemetry as m


class MonitorMaintenanceRepository:
    async def cleanup_expired(self, cutoff_at: datetime, dry_run: bool) -> tuple[int, int, int]:
        """返回过期 trace 数、实际删除 span 数和 trace 数（同一事务内完成）。"""
        async with session_scope() as session:
            expired = int(await session.scalar(
                select(func.count()).select_from(m.Trace).where(m.Trace.started_at < cutoff_at)
            ) or 0)
            if dry_run or not expired:
                return expired, 0, 0
            expired_ids = select(m.Trace.trace_id).where(m.Trace.started_at < cutoff_at)
            span_result = await session.execute(
                delete(m.TraceSpan).where(m.TraceSpan.trace_id.in_(expired_ids))
            )
            trace_result = await session.execute(delete(m.Trace).where(m.Trace.started_at < cutoff_at))
            # asyncpg 驱动对 DELETE 返回准确 rowcount
            return (
                expired,
                int(getattr(span_result, "rowcount", 0) or 0),
                int(getattr(trace_result, "rowcount", 0) or 0),
            )

    async def cleanup_orphans(self, dry_run: bool) -> int:
        orphan = ~exists(select(1).where(m.Trace.trace_id == m.TraceSpan.trace_id))
        async with session_scope() as session:
            count = int(await session.scalar(
                select(func.count()).select_from(m.TraceSpan).where(orphan)
            ) or 0)
            if not dry_run and count:
                await session.execute(delete(m.TraceSpan).where(orphan))
            return count
