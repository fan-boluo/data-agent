"""评分数据访问：业务库只读 SQL 执行 + eval_scores 评分读写（连接统一由 db.postgres 提供）。"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import asyncpg
from sqlalchemy import delete, select

from codegenx.ai_service.eval.score.dto import EvalScoreInputDTO
from codegenx.ai_service.utils.config import config
from db.postgres.business_client import business_transaction
from db.postgres.orm_session import session_scope
from db.postgres.tables import telemetry as m


def _timeout() -> float:
    """单条 SQL 执行超时（秒）。"""
    return float(config.eval_config.sql_timeout_seconds)


async def fetch_all(db_name: str, sql: str) -> tuple[list[dict[str, Any]] | None, str | None]:
    """执行只读 SQL 取全量行；返回 (rows, error)。"""
    try:
        async with business_transaction(db_name) as conn:
            records = await asyncio.wait_for(conn.fetch(sql), _timeout())
        return [dict(r) for r in records], None
    except Exception as exc:  # noqa: BLE001 - 统一转错误文本给调用方判定
        return None, str(exc)[:300]


async def fetch_scalar(db_name: str, sql: str) -> tuple[Any, str | None]:
    """执行只读 SQL 取单值（如 count(*)）；返回 (value, error)。"""
    try:
        async with business_transaction(db_name) as conn:
            return await asyncio.wait_for(conn.fetchval(sql), _timeout()), None
    except Exception as exc:  # noqa: BLE001
        return None, str(exc)[:300]


def _cap_rows(rows: list[asyncpg.Record], max_rows: int) -> list[dict[str, Any]]:
    """行数硬上限截断（截断不作为判错依据）。"""
    return [dict(r) for r in rows[:max_rows]]


async def execute_rows(
    db_name: str,
    sql: str,
    max_rows: int,
) -> tuple[list[dict[str, Any]] | None, Exception | None]:
    """执行模型提交的 SQL；返回 (行, 异常)，由调用方按异常类型归类 error_type。"""
    try:
        async with business_transaction(db_name) as conn:
            rows = await asyncio.wait_for(conn.fetch(sql), _timeout())
        return _cap_rows(rows, max_rows), None
    except Exception as exc:  # noqa: BLE001
        return None, exc


def _parse_explain_cost(rows: list[asyncpg.Record] | list[dict[str, Any]]) -> float | None:
    """EXPLAIN (FORMAT JSON) 结果 → Plan."Total Cost"；结构异常返回 None。"""
    try:
        payload = rows[0]["QUERY PLAN"]
        if isinstance(payload, str):
            payload = json.loads(payload)
        return float(payload[0]["Plan"]["Total Cost"])
    except Exception:  # noqa: BLE001 - 计划成本缺失不影响判定
        return None


async def explain_cost(db_name: str, sql: str) -> float | None:
    """对单条 SQL 跑 EXPLAIN（不实际执行）；失败记缺失。"""
    try:
        async with business_transaction(db_name) as conn:
            rows = await asyncio.wait_for(conn.fetch(f"EXPLAIN (FORMAT JSON) {sql}"), _timeout())
        return _parse_explain_cost(rows)
    except Exception:  # noqa: BLE001
        return None


async def sum_explain_cost(db_name: str, sqls: list[str]) -> float | None:
    """SQL 序列计划成本之和（对齐 LiveSQLBench 序列口径）；全部失败记 None。"""
    total = 0.0
    found = False
    for sql in sqls:
        cost = await explain_cost(db_name, sql)
        if cost is not None:
            total += cost
            found = True
    return total if found else None


# ============================================================= eval_scores 读写


async def scores(trace_ids: list[str], evaluator: str) -> list[m.EvalScore]:
    """指定 trace 集合内某 evaluator 的评分行（按写入序）。"""
    ids = [trace_id for trace_id in trace_ids if trace_id]
    if not ids:
        return []
    stmt = (
        select(m.EvalScore)
        .where(m.EvalScore.trace_id.in_(ids), m.EvalScore.evaluator == evaluator)
        .order_by(m.EvalScore.id)
    )
    async with session_scope() as session:
        return list((await session.scalars(stmt)).all())


async def replace_scores(
    trace_id: str,
    evaluator: str,
    rows: list[EvalScoreInputDTO],
) -> None:
    """同一 trace + evaluator 的评分整体替换（重评时只保留最新一份）。"""
    if not rows:
        return
    async with session_scope() as session:
        await session.execute(
            delete(m.EvalScore).where(m.EvalScore.trace_id == trace_id, m.EvalScore.evaluator == evaluator)
        )
        session.add_all(
            [
                m.EvalScore(
                    trace_id=trace_id,
                    case_id=row.case_id,
                    name=row.name,
                    value=row.value,
                    comment=row.comment or None,
                    evaluator=evaluator,
                )
                for row in rows
            ]
        )


async def upsert_score(
    trace_id: str,
    case_id: int | None,
    evaluator: str,
    name: str,
    value: float | None,
    comment: str,
) -> None:
    """同名评分覆盖写（同 trace + evaluator + name 只保留最新结论）。"""
    async with session_scope() as session:
        await session.execute(
            delete(m.EvalScore).where(
                m.EvalScore.trace_id == trace_id,
                m.EvalScore.evaluator == evaluator,
                m.EvalScore.name == name,
            )
        )
        session.add(
            m.EvalScore(
                trace_id=trace_id,
                case_id=case_id,
                name=name,
                value=value,
                comment=comment or None,
                evaluator=evaluator,
            )
        )
