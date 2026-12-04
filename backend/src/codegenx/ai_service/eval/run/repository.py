"""评测运行（eval_runs / eval_run_items）数据访问（ORM）。

run 状态机：pending → queued → running → completed/failed；取消为协作式。
本层只做读写并返回实体/标量，状态迁移与命名等业务规则由 service 负责。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from codegenx.ai_service.eval.constants import (
    ITEM_FAILED,
    ITEM_RUNNING,
    RUN_STATUS_PENDING,
    RUN_STATUS_QUEUED,
    RUN_STATUS_RUNNING,
)
from db.postgres.orm_session import session_scope
from db.postgres.tables import telemetry as m
from shared.models.orm_utils import utcnow


async def create_run(
    dataset_id: int,
    name: str,
    dataset_version_id: int | None = None,
    baseline_run_id: int | None = None,
    limit_count: int = 0,
    source: str = "api",
) -> m.EvalRun:
    """建 run（pending）。dataset_version_id 为空表示按当前草稿题集执行。"""
    async with session_scope() as session:
        run = m.EvalRun(
            dataset_id=dataset_id,
            name=name,
            dataset_version_id=dataset_version_id,
            baseline_run_id=baseline_run_id,
            limit_count=limit_count,
            source=source,
        )
        session.add(run)
        await session.flush()
        await session.refresh(run)  # 取回 status/created_at 等库端默认值
        return run


async def get_run(run_id: int) -> m.EvalRun | None:
    async with session_scope() as session:
        return await session.get(m.EvalRun, run_id)


async def list_runs(
    dataset_id: int | None = None,
    limit: int = 20,
    status: str = "",
) -> list[m.EvalRun]:
    """历史 run 列表（按创建时间倒序），用于任务列表/榜单/对比入口。"""
    stmt = select(m.EvalRun)
    if dataset_id:
        stmt = stmt.where(m.EvalRun.dataset_id == dataset_id)
    if status:
        stmt = stmt.where(m.EvalRun.status == status)
    stmt = stmt.order_by(m.EvalRun.id.desc()).limit(limit)
    async with session_scope() as session:
        return list((await session.scalars(stmt)).all())


async def next_pending_run() -> m.EvalRun | None:
    """队列取下一个待执行任务（创建序），并原子置为排队中防止重复领取。"""
    target = (
        select(m.EvalRun.id)
        .where(m.EvalRun.status == RUN_STATUS_PENDING)
        .order_by(m.EvalRun.id)
        .limit(1)
        .scalar_subquery()
    )
    stmt = (
        update(m.EvalRun)
        .where(m.EvalRun.id == target)
        .values(status=RUN_STATUS_QUEUED, updated_at=utcnow())
        .returning(m.EvalRun.id)
        .execution_options(synchronize_session=False)
    )
    async with session_scope() as session:
        claimed_id = (await session.execute(stmt)).scalar_one_or_none()
        if claimed_id is None:
            return None
        return await session.get(m.EvalRun, claimed_id)


async def is_cancel_requested(run_id: int) -> bool:
    """run 是否被请求取消（worker 在题目间隙协作式检查）。"""
    async with session_scope() as session:
        return bool(await session.scalar(select(m.EvalRun.cancel_requested).where(m.EvalRun.id == run_id)))


async def start_run(run_id: int, case_total: int) -> bool:
    """置 running 并初始化进度与取消标志；run 不存在返回 False。"""
    async with session_scope() as session:
        run = await session.get(m.EvalRun, run_id)
        if run is None:
            return False
        run.status = RUN_STATUS_RUNNING
        run.case_total, run.case_done, run.case_failed = case_total, 0, 0
        run.started_at, run.updated_at = utcnow(), utcnow()
        run.cancel_requested = False
        return True


async def update_run(
    run_id: int,
    *,
    status: str | None = None,
    metrics: dict[str, Any] | None = None,
    report_md: str | None = None,
    error: str | None = None,
    ended_at: datetime | None = None,
) -> bool:
    """按列更新 run；入参 None 表示不修改，run 不存在返回 False。"""
    edits: dict[str, Any] = {
        field: value
        for field, value in (
            ("status", status),
            ("metrics", metrics),
            ("report_md", report_md),
            ("error", error),
            ("ended_at", ended_at),
        )
        if value is not None
    }
    if not edits:
        return False
    async with session_scope() as session:
        run = await session.get(m.EvalRun, run_id)
        if run is None:
            return False
        for field, value in edits.items():  # metrics 为 JSONB，直接赋对象
            setattr(run, field, value)
        run.updated_at = utcnow()
        return True


async def set_cancel_requested(run_id: int, cancel_requested: bool) -> bool:
    """置/清取消标志（running 任务由 worker 在题目间隙终止）。"""
    async with session_scope() as session:
        run = await session.get(m.EvalRun, run_id)
        if run is None:
            return False
        run.cancel_requested = cancel_requested
        run.updated_at = utcnow()
        return True


async def bump_progress(run_id: int, done: int = 0, failed: int = 0) -> None:
    """进度自增（并发场景下用 SQL 自增，避免读改写丢更新）。"""
    stmt = (
        update(m.EvalRun)
        .where(m.EvalRun.id == run_id)
        .values(
            case_done=m.EvalRun.case_done + done,
            case_failed=m.EvalRun.case_failed + failed,
            updated_at=utcnow(),
        )
        .execution_options(synchronize_session=False)
    )
    async with session_scope() as session:
        await session.execute(stmt)


# ---- run_items ----


async def ensure_items(run_id: int, case_ids: list[int]) -> None:
    """为本次要跑的题建 pending 行（重复触发幂等）。"""
    if not case_ids:
        return
    stmt = (
        pg_insert(m.EvalRunItem)
        .values([{"run_id": run_id, "case_id": case_id} for case_id in case_ids])
        .on_conflict_do_nothing(index_elements=[m.EvalRunItem.run_id, m.EvalRunItem.case_id])
    )
    async with session_scope() as session:
        await session.execute(stmt)


async def mark_item_running(run_id: int, case_id: int, trace_id: str) -> bool:
    """逐题开始：置 running 并记录本轮 trace。"""
    async with session_scope() as session:
        item = await session.scalar(
            select(m.EvalRunItem).where(m.EvalRunItem.run_id == run_id, m.EvalRunItem.case_id == case_id)
        )
        if item is None:
            return False
        item.status = ITEM_RUNNING
        item.trace_id = trace_id
        item.updated_at = utcnow()
        return True


async def save_item_result(
    run_id: int,
    case_id: int,
    *,
    status: str,
    ex: float | None,
    valid_sql: float | None,
    error_type: str,
    detail: str | None,
    steps: int | None,
    tool_calls: int | None,
    tool_failures: int | None,
    context_usage: float | None,
    duration_ms: float | None,
    efficiency: dict[str, Any] | None,
    table_recall: dict[str, Any] | None,
) -> bool:
    """回写单题评分与 trace 派生指标。"""
    async with session_scope() as session:
        item = await session.scalar(
            select(m.EvalRunItem).where(m.EvalRunItem.run_id == run_id, m.EvalRunItem.case_id == case_id)
        )
        if item is None:
            return False
        item.status, item.ex, item.valid_sql = status, ex, valid_sql
        item.error_type, item.detail = error_type, detail
        item.steps, item.tool_calls, item.tool_failures = steps, tool_calls, tool_failures
        item.context_usage, item.duration_ms = context_usage, duration_ms
        item.efficiency, item.table_recall = efficiency, table_recall
        item.updated_at = utcnow()
        return True


async def mark_item_failed(run_id: int, case_id: int, error: str, duration_ms: float | None) -> bool:
    """逐题失败：置 failed 并落错误原因（不影响整轮）。"""
    async with session_scope() as session:
        item = await session.scalar(
            select(m.EvalRunItem).where(m.EvalRunItem.run_id == run_id, m.EvalRunItem.case_id == case_id)
        )
        if item is None:
            return False
        item.status = ITEM_FAILED
        item.error = error
        item.duration_ms = duration_ms
        item.updated_at = utcnow()
        return True


def _case_source(
    dataset_version_id: int | None,
) -> tuple[type[m.EvalCase] | type[m.EvalCaseVersion], Any, list[Any]]:
    """逐题结果的题面来源：绑定版本读快照，否则读当前草稿题集。"""
    if dataset_version_id:
        return (
            m.EvalCaseVersion,
            m.EvalCaseVersion.case_id,
            [m.EvalCaseVersion.version_id == dataset_version_id],
        )
    return m.EvalCase, m.EvalCase.id, []


async def list_items(
    run_id: int,
    limit: int = 500,
) -> list[tuple[m.EvalRunItem, m.EvalCase | m.EvalCaseVersion]]:
    """run 内逐题结果 + 题面实体（前端结果表与服务端汇总共用）。"""
    run = await get_run(run_id)
    model, case_id_col, conds = _case_source(run.dataset_version_id if run else None)
    stmt = (
        select(m.EvalRunItem, model)
        .join(model, case_id_col == m.EvalRunItem.case_id)
        .where(m.EvalRunItem.run_id == run_id, *conds)
        .order_by(m.EvalRunItem.case_id)
        .limit(limit)
    )
    async with session_scope() as session:
        rows = (await session.execute(stmt)).all()
    return [(row[0], row[1]) for row in rows]


async def get_item_detail(
    run_id: int,
    case_id: int,
) -> tuple[m.EvalRunItem, m.EvalCase | m.EvalCaseVersion] | None:
    """单题结果 + 题面实体，单题详情页数据主体。"""
    run = await get_run(run_id)
    model, case_id_col, conds = _case_source(run.dataset_version_id if run else None)
    stmt = (
        select(m.EvalRunItem, model)
        .join(model, case_id_col == m.EvalRunItem.case_id)
        .where(m.EvalRunItem.run_id == run_id, m.EvalRunItem.case_id == case_id, *conds)
    )
    async with session_scope() as session:
        row = (await session.execute(stmt)).first()
    if row is None:
        return None
    return row[0], row[1]
