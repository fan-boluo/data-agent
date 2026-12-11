"""指标卡数据访问：管理端列表与写入（全 ORM）。

不抛业务错误码、不做权限判断；查不到返回 None，写操作返回是否命中，唯一键判重交由 service。
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from codegenx.ai_service.semantic.metrics.metric_binding import compute_semantic_binding, metric_definition
from codegenx.ai_service.semantic.metrics.metric_dto import MetricWriteDTO
from db.postgres.tables import semantic as m


async def list_metrics(db: AsyncSession, datasource_id: int, schema: str = "") -> list[m.MetaMetric]:
    """指标卡列表：已审核优先，全部状态均返回；schema 为空表示该仓库全部。"""
    stmt = select(m.MetaMetric).where(m.MetaMetric.datasource_id == datasource_id)
    if schema:
        stmt = stmt.where(m.MetaMetric.schema_name == schema)
    rows = (
        await db.scalars(
            stmt.order_by(
                sa.case((m.MetaMetric.status == "verified", 0), else_=1),
                m.MetaMetric.id,
            )
        )
    ).all()
    return list(rows)


async def get_metric(db: AsyncSession, metric_id: int) -> m.MetaMetric | None:
    return await db.get(m.MetaMetric, metric_id)


async def metric_name_exists(db: AsyncSession, datasource_id: int, name: str, exclude_id: int | None = None) -> bool:
    stmt = (
        select(sa.func.count())
        .select_from(m.MetaMetric)
        .where(m.MetaMetric.datasource_id == datasource_id, m.MetaMetric.name == name)
    )
    if exclude_id is not None:
        stmt = stmt.where(m.MetaMetric.id != exclude_id)
    return bool(await db.scalar(stmt))


async def insert_metric(db: AsyncSession, datasource_id: int, data: MetricWriteDTO) -> int:
    entity = m.MetaMetric(
        datasource_id=datasource_id,
        name=data.name or "",
        schema_name=data.schema_name or "",
        expression=data.expression or {},
        synonyms=data.synonyms or [],
        definition=data.definition or "",
        default_filters=data.default_filters or "",
        default_time_field=data.default_time_field or "",
        dimensions=data.dimensions or [],
        status=data.status or "draft",
    )
    entity.semantic_binding = compute_semantic_binding(metric_definition(entity))
    db.add(entity)
    await db.flush()
    return int(entity.id)


async def update_metric(db: AsyncSession, metric_id: int, data: MetricWriteDTO) -> bool:
    """按 DTO 中非 None 字段做部分更新；口径变更版本自增并重算 semantic_binding。"""
    entity = await get_metric(db, metric_id)
    if entity is None:
        return False
    updates: dict[str, object] = {
        key: value
        for key, value in {
            "name": data.name,
            "schema_name": data.schema_name,
            "expression": data.expression,
            "synonyms": data.synonyms,
            "definition": data.definition,
            "default_filters": data.default_filters,
            "default_time_field": data.default_time_field,
            "dimensions": data.dimensions,
            "status": data.status,
        }.items()
        if value is not None
    }
    if not updates:
        return True
    for key, value in updates.items():
        setattr(entity, key, value)
    entity.semantic_binding = compute_semantic_binding(metric_definition(entity))
    entity.version = int(entity.version or 1) + 1
    entity.updated_at = sa.func.now()  # type: ignore[assignment]
    await db.flush()
    return True
