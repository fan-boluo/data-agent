"""人工复核数据访问：只读 run 内题目的 trace 关联（评分读写归 trace 域）。"""

from __future__ import annotations

from sqlalchemy import select

from db.postgres.orm_session import session_scope
from db.postgres.tables import telemetry as m


async def run_trace_ids(run_id: int) -> list[str]:
    """run 内已落 trace 的题（人工评分的关联键，按题号）。"""
    stmt = (
        select(m.EvalRunItem.trace_id)
        .where(m.EvalRunItem.run_id == run_id, m.EvalRunItem.trace_id.is_not(None))
        .order_by(m.EvalRunItem.case_id)
    )
    async with session_scope() as session:
        return [trace_id for trace_id in (await session.scalars(stmt)).all() if trace_id]


async def pending_review_rows(run_id: int) -> list[tuple[int, str, str]]:
    """待复核候选：EX=0 且有 trace；是否已标注由 service 结合 trace 评分判定。"""
    stmt = (
        select(m.EvalRunItem.case_id, m.EvalRunItem.trace_id, m.EvalRunItem.error_type)
        .where(
            m.EvalRunItem.run_id == run_id,
            m.EvalRunItem.ex == 0,
            m.EvalRunItem.trace_id.is_not(None),
        )
        .order_by(m.EvalRunItem.case_id)
    )
    async with session_scope() as session:
        return [
            (case_id, trace_id, error_type or "")
            for case_id, trace_id, error_type in (await session.execute(stmt)).all()
        ]
