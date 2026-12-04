"""题集与版本数据访问（ORM，PG 元库）。

只做单表/关联查询与写入，返回 ORM 实体或标量；
业务校验（引用禁止删除、空题集不可发布）与 VO 组装留在 service。
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from codegenx.ai_service.eval.dataset.constants import VERSION_CASE_FIELDS
from db.postgres.orm_session import session_scope
from db.postgres.tables import telemetry as m


async def list_datasets() -> list[m.EvalDataset]:
    """全部评测题集（按主键排序）。"""
    async with session_scope() as session:
        return list((await session.scalars(
            select(m.EvalDataset).order_by(m.EvalDataset.id))).all())


async def list_case_counts() -> list[tuple[int, int, int]]:
    """各题集题目数：(dataset_id, 题目总数, verified 题数)。"""
    stmt = (
        select(
            m.EvalCase.dataset_id,
            func.count(m.EvalCase.id),
            func.count(m.EvalCase.id).filter(m.EvalCase.status == "verified"),
        )
        .group_by(m.EvalCase.dataset_id)
    )
    async with session_scope() as session:
        rows = (await session.execute(stmt)).all()
    return [(int(dataset_id), int(total), int(verified)) for dataset_id, total, verified in rows]


async def get_dataset(dataset_id: int | None = None, name: str | None = None) -> m.EvalDataset | None:
    """按 id 或 name 取题集（二选一）。"""
    async with session_scope() as session:
        if dataset_id:
            return await session.get(m.EvalDataset, dataset_id)
        if name:
            return await session.scalar(
                select(m.EvalDataset).where(m.EvalDataset.name == name))
    return None


async def create_dataset(name: str, description: str = "") -> m.EvalDataset | None:
    """新建题集；name 唯一冲突返回 None。"""
    stmt = (
        pg_insert(m.EvalDataset)
        .values(name=name, description=description)
        .on_conflict_do_nothing(index_elements=[m.EvalDataset.name])
        .returning(m.EvalDataset.id)
    )
    async with session_scope() as session:
        new_id = (await session.execute(stmt)).scalar_one_or_none()
        if new_id is None:
            return None
        return await session.get(m.EvalDataset, new_id)


async def update_dataset(dataset_id: int, name: str, description: str) -> m.EvalDataset | None:
    """编辑题集元信息（重名校验由 service 先做）。"""
    async with session_scope() as session:
        dataset = await session.get(m.EvalDataset, dataset_id)
        if dataset is None:
            return None
        dataset.name, dataset.description = name, description
        await session.flush()
        return dataset


async def dataset_name_taken(name: str, exclude_id: int = 0) -> bool:
    """题集名是否已被其他题集占用。"""
    stmt = (
        select(m.EvalDataset.id)
        .where(m.EvalDataset.name == name, m.EvalDataset.id != exclude_id)
        .limit(1)
    )
    async with session_scope() as session:
        return await session.scalar(stmt) is not None


async def has_run_reference(dataset_id: int) -> bool:
    """题集是否已被评测运行引用（历史结果需可溯源，禁止删除）。"""
    stmt = (
        select(func.count())
        .select_from(m.EvalRun)
        .where(m.EvalRun.dataset_id == dataset_id)
    )
    async with session_scope() as session:
        used = await session.scalar(stmt)
    return bool(int(used or 0))


async def delete_dataset(dataset_id: int) -> bool:
    """删除题集及其题目/版本；返回是否命中题集行（引用校验由 service 负责）。"""
    version_ids = select(m.EvalDatasetVersion.id).where(
        m.EvalDatasetVersion.dataset_id == dataset_id)
    async with session_scope() as session:
        dataset = await session.get(m.EvalDataset, dataset_id)
        if dataset is None:
            return False
        await session.execute(delete(m.EvalCaseVersion).where(
            m.EvalCaseVersion.version_id.in_(version_ids)))
        await session.execute(delete(m.EvalDatasetVersion).where(
            m.EvalDatasetVersion.dataset_id == dataset_id))
        await session.execute(delete(m.EvalCase).where(
            m.EvalCase.dataset_id == dataset_id))
        await session.delete(dataset)
        return True


async def publish_version(
    dataset_id: int, remark: str = "", source: str = "manual",
) -> m.EvalDatasetVersion | None:
    """发布题集版本：行级快照当前全部题目（含 draft，run 只消费其中 verified）。

    题集不存在或无题目返回 None；版本号按 dataset 内 max+1。
    """
    async with session_scope() as session:
        if await session.get(m.EvalDataset, dataset_id) is None:
            return None
        cases = list((await session.scalars(
            select(m.EvalCase)
            .where(m.EvalCase.dataset_id == dataset_id)
            .order_by(m.EvalCase.id))).all())
        if not cases:
            return None
        last_no = await session.scalar(
            select(func.max(m.EvalDatasetVersion.version_no))
            .where(m.EvalDatasetVersion.dataset_id == dataset_id))
        version = m.EvalDatasetVersion(
            dataset_id=dataset_id, version_no=int(last_no or 0) + 1,
            case_count=len(cases), source=source, remark=remark)
        session.add(version)
        await session.flush()  # 取回版本 id
        session.add_all([
            m.EvalCaseVersion(
                version_id=version.id, case_id=case.id,
                **{field: getattr(case, field) for field in VERSION_CASE_FIELDS})
            for case in cases
        ])
        await session.flush()
        await session.refresh(version)
        return version


async def list_versions(dataset_id: int) -> list[m.EvalDatasetVersion]:
    """题集版本列表（倒序）。"""
    stmt = (
        select(m.EvalDatasetVersion)
        .where(m.EvalDatasetVersion.dataset_id == dataset_id)
        .order_by(m.EvalDatasetVersion.version_no.desc())
    )
    async with session_scope() as session:
        return list((await session.scalars(stmt)).all())


async def get_version(version_id: int) -> m.EvalDatasetVersion | None:
    async with session_scope() as session:
        return await session.get(m.EvalDatasetVersion, version_id)


async def list_version_cases(version_id: int, limit: int = 0) -> list[m.EvalCaseVersion]:
    """版本快照取待评题目（口径同 case 的 verified 过滤，但读快照，不受后续修订影响）。

    快照行的 case_id 为原 eval_cases.id，runner 的逐题结果与 trace 编码沿用该值。
    """
    stmt = (
        select(m.EvalCaseVersion)
        .where(
            m.EvalCaseVersion.version_id == version_id,
            m.EvalCaseVersion.status == "verified",
            sa.or_(
                sa.and_(m.EvalCaseVersion.answer_type == "sql",
                        m.EvalCaseVersion.expected_result.is_not(None)),
                sa.and_(m.EvalCaseVersion.answer_type == "text",
                        m.EvalCaseVersion.text_config.is_not(None)),
            ),
        )
        .order_by(m.EvalCaseVersion.case_id)
    )
    if limit and limit > 0:
        stmt = stmt.limit(limit)
    async with session_scope() as session:
        return list((await session.scalars(stmt)).all())


async def version_case_rows(version_id: int) -> list[m.EvalCaseVersion]:
    """版本快照全部题目行（diff 用，含 draft）。"""
    stmt = select(m.EvalCaseVersion).where(m.EvalCaseVersion.version_id == version_id)
    async with session_scope() as session:
        return list((await session.scalars(stmt)).all())


async def draft_case_rows(dataset_id: int) -> list[m.EvalCase]:
    """题集当前草稿题目行（diff 基准为"当前草稿"时使用）。"""
    stmt = select(m.EvalCase).where(m.EvalCase.dataset_id == dataset_id)
    async with session_scope() as session:
        return list((await session.scalars(stmt)).all())
