"""题目数据访问（ORM，PG 元库）。

管理端 CRUD 与导入 upsert 共用同一 ORM 模型；本层只做读写，
"修改即置回 draft""删除引用守卫"等业务规则由 service 负责。
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import load_only

from codegenx.ai_service.eval.case.constants import CASE_LIST_FIELDS
from db.postgres.orm_session import session_scope
from db.postgres.tables import telemetry as m
from shared.models.orm_utils import utcnow

# ============================================================= 管理端


async def list_cases_admin(
    dataset_id: int,
    *,
    status: str = "",
    answer_type: str = "",
    difficulty: str = "",
    keyword: str = "",
    page: int = 1,
    size: int = 20,
) -> tuple[list[m.EvalCase], int]:
    """管理端题目分页（按列表字段加载，不回传 expected_result 大字段）。"""
    conditions = [m.EvalCase.dataset_id == dataset_id]
    if status:
        conditions.append(m.EvalCase.status == status)
    if answer_type:
        conditions.append(m.EvalCase.answer_type == answer_type)
    if difficulty:
        conditions.append(m.EvalCase.difficulty == difficulty)
    if keyword:
        conditions.append(sa.or_(m.EvalCase.question.ilike(f"%{keyword}%"), m.EvalCase.case_code.ilike(f"%{keyword}%")))
    stmt = (
        select(m.EvalCase)
        .options(load_only(*(getattr(m.EvalCase, field) for field in CASE_LIST_FIELDS)))
        .where(*conditions)
        .order_by(m.EvalCase.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    total_stmt = select(func.count()).select_from(m.EvalCase).where(*conditions)
    async with session_scope() as session:
        rows = list((await session.scalars(stmt)).all())
        total = await session.scalar(total_stmt)
    return rows, int(total or 0)


async def get_case(case_id: int, dataset_id: int | None = None) -> m.EvalCase | None:
    """题目详情（含全部字段）；dataset_id 用于校验归属。"""
    conditions = [m.EvalCase.id == case_id]
    if dataset_id:
        conditions.append(m.EvalCase.dataset_id == dataset_id)
    async with session_scope() as session:
        return await session.scalar(select(m.EvalCase).where(*conditions))


async def update_case(
    case_id: int,
    *,
    question: str | None = None,
    difficulty: str | None = None,
    tables_used: list[str] | None = None,
    sql_query: str | None = None,
    text_config: dict[str, Any] | None = None,
) -> m.EvalCase | None:
    """按列更新题目：任何修改置回 draft，sql_query 变更则参考结果失效。

    入参 None 表示不修改；无有效字段或题目不存在返回 None。
    """
    edits = {
        field: value
        for field, value in (
            ("question", question),
            ("difficulty", difficulty),
            ("tables_used", tables_used),
            ("sql_query", sql_query),
            ("text_config", text_config),
        )
        if value is not None
    }
    if not edits:
        return None
    async with session_scope() as session:
        case = await session.get(m.EvalCase, case_id)
        if case is None:
            return None
        if sql_query is not None and sql_query != case.sql_query:
            case.expected_result = None
        for field, value in edits.items():
            setattr(case, field, value)
        case.status = "draft"
        await session.flush()
        return case


async def has_run_item_reference(case_id: int) -> bool:
    """题目是否已被逐题结果引用（历史结果需可溯源，禁止删除）。"""
    stmt = select(func.count()).select_from(m.EvalRunItem).where(m.EvalRunItem.case_id == case_id)
    async with session_scope() as session:
        referenced = await session.scalar(stmt)
    return bool(int(referenced or 0))


async def delete_case(case_id: int) -> bool:
    """删除题目；返回是否命中题目行（引用校验由 service 负责）。"""
    async with session_scope() as session:
        case = await session.get(m.EvalCase, case_id)
        if case is None:
            return False
        await session.delete(case)
        return True


async def list_cases(dataset_id: int, limit: int = 0) -> list[m.EvalCase]:
    """run 消费口径：仅 verified 且判定配置齐备（sql 需参考结果，text 需比对配置）。"""
    stmt = (
        select(m.EvalCase)
        .where(
            m.EvalCase.dataset_id == dataset_id,
            m.EvalCase.status == "verified",
            sa.or_(
                sa.and_(m.EvalCase.answer_type == "sql", m.EvalCase.expected_result.is_not(None)),
                sa.and_(m.EvalCase.answer_type == "text", m.EvalCase.text_config.is_not(None)),
            ),
        )
        .order_by(m.EvalCase.id)
    )
    if limit and limit > 0:
        stmt = stmt.limit(limit)
    async with session_scope() as session:
        return list((await session.scalars(stmt)).all())


# ============================================================= 导入 upsert


async def upsert_dataset(name: str, description: str = "") -> int:
    """按 name 取题集 id，不存在则创建（导入未指定 dataset_id 时用）。"""
    stmt = (
        pg_insert(m.EvalDataset)
        .values(name=name, description=description)
        .on_conflict_do_update(
            index_elements=[m.EvalDataset.name],
            set_={m.EvalDataset.description: m.EvalDataset.description},  # no-op，为了 RETURNING
        )
        .returning(m.EvalDataset.id)
    )
    async with session_scope() as session:
        return int((await session.execute(stmt)).scalar_one())


async def upsert_case(
    dataset_id: int,
    case_code: str,
    question: str,
    answer_type: str,
    db_name: str,
    difficulty: str,
    domain: str,
    biz_intention: str,
    category: Any,
    knowledge_id: Any,
    business_tags: Any,
    tables_used: Any,
    split: str,
    sql_query: str,
    sql_compare: Any,
    efficiency: bool,
    expected_result: Any,
    text_config: Any,
    status: str,
) -> tuple[int, bool]:
    """按 (dataset_id, case_code) upsert 题目；返回 (id, 是否新建)。

    库内 judged 题默认保留其 expected_result（人工修正过参考结果，重导不覆盖）。
    """
    stmt = (
        pg_insert(m.EvalCase)
        .values(
            dataset_id=dataset_id,
            case_code=case_code,
            question=question,
            answer_type=answer_type,
            db_name=db_name,
            difficulty=difficulty,
            domain=domain,
            biz_intention=biz_intention,
            category=category,
            knowledge_id=knowledge_id,
            business_tags=business_tags,
            tables_used=tables_used,
            split=split,
            sql_query=sql_query,
            sql_compare=sql_compare,
            efficiency=efficiency,
            expected_result=expected_result,
            text_config=text_config,
            status=status,
        )
        .on_conflict_do_update(
            index_elements=[m.EvalCase.dataset_id, m.EvalCase.case_code],
            set_={
                m.EvalCase.question: question,
                m.EvalCase.answer_type: answer_type,
                m.EvalCase.db_name: db_name,
                m.EvalCase.difficulty: difficulty,
                m.EvalCase.domain: domain,
                m.EvalCase.biz_intention: biz_intention,
                m.EvalCase.category: category,
                m.EvalCase.knowledge_id: knowledge_id,
                m.EvalCase.business_tags: business_tags,
                m.EvalCase.tables_used: tables_used,
                m.EvalCase.split: split,
                m.EvalCase.sql_query: sql_query,
                m.EvalCase.sql_compare: sql_compare,
                m.EvalCase.efficiency: efficiency,
                # judged 题保留人工修正过的参考结果，其余按本次导入覆盖
                m.EvalCase.expected_result: sa.case(
                    (m.EvalCase.status == "judged", m.EvalCase.expected_result),
                    else_=sa.cast(expected_result, m.EvalCase.expected_result.type),
                ),
                m.EvalCase.text_config: text_config,
                m.EvalCase.status: status,
                m.EvalCase.updated_at: utcnow(),
            },
        )
        .returning(m.EvalCase.id, sa.text("(xmax = 0) AS inserted"))
    )
    async with session_scope() as session:
        row = (await session.execute(stmt)).one()
    return int(row[0]), bool(row[1])


async def count_dataset_cases(dataset_id: int) -> int:
    """题集题目数（导入结果回执）。"""
    stmt = select(func.count()).select_from(m.EvalCase).where(m.EvalCase.dataset_id == dataset_id)
    async with session_scope() as session:
        return int(await session.scalar(stmt) or 0)


async def mark_case_verified(case_id: int, expected: Any = None) -> bool:
    """重新校验后回写为 verified；SQL 题同时刷新参考结果。"""
    async with session_scope() as session:
        case = await session.get(m.EvalCase, case_id)
        if case is None:
            return False
        case.status = "verified"
        if expected is not None:
            case.expected_result = expected
        case.updated_at = utcnow()
        return True
