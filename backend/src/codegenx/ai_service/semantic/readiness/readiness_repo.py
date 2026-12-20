"""就绪判定取数：按 schema 汇总表/列/指标/关系现状（全 ORM）。

只做只读聚合，不含等级判定业务规则（在 service 层）；返回原始计数与样例名，
查不到返回 0 / 空集合，不抛业务异常。
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from codegenx.ai_service.semantic.readiness.freshness import FRESHNESS_COLUMN_NAMES
from db.postgres.tables import semantic as m


async def get_datasource(db: AsyncSession, datasource_id: int) -> m.MetaDatasource | None:
    return await db.get(m.MetaDatasource, datasource_id)


async def schema_total_by_datasource(db: AsyncSession, datasource_id: int) -> dict[str, int]:
    """已采集 schema → 非废弃表数（就绪判定的 schema 清单来源）。"""
    rows = (
        await db.execute(
            select(m.MetaSchema.name, sa.func.count(m.MetaTable.id))
            .outerjoin(
                m.MetaTable,
                sa.and_(m.MetaTable.schema_id == m.MetaSchema.id, m.MetaTable.status != "deprecated"),
            )
            .where(m.MetaSchema.datasource_id == datasource_id)
            .group_by(m.MetaSchema.name)
        )
    ).all()
    return {name: int(total) for name, total in rows}


async def table_stats_by_schema(db: AsyncSession, datasource_id: int, schema: str = "") -> dict[str, dict[str, int]]:
    """schema → {table_total, table_verified, column_total, column_annotated, freshness_tables}。

    column_annotated = role != 'unknown' 的列数（列可解析口径）；
    freshness_tables = 登记了约定批次列（update_time/etl_date 等）的表数（新鲜度口径）。
    """
    annotated = (
        select(sa.func.count())
        .where(m.MetaColumn.table_id == m.MetaTable.id, m.MetaColumn.role != "unknown")
        .scalar_subquery()
    )
    column_total = select(sa.func.count()).where(m.MetaColumn.table_id == m.MetaTable.id).scalar_subquery()
    freshness_per_table = (
        select(sa.func.count())
        .where(
            m.MetaColumn.table_id == m.MetaTable.id,
            sa.func.lower(m.MetaColumn.name).in_(sorted({n.lower() for n in FRESHNESS_COLUMN_NAMES})),
        )
        .scalar_subquery()
    )
    stmt = (
        select(
            m.MetaSchema.name.label("schema_name"),
            sa.func.count(m.MetaTable.id).label("table_total"),
            sa.func.count().filter(m.MetaTable.status == "verified").label("table_verified"),
            sa.func.coalesce(sa.func.sum(column_total), 0).label("column_total"),
            sa.func.coalesce(sa.func.sum(annotated), 0).label("column_annotated"),
            sa.func.coalesce(sa.func.sum(sa.case((freshness_per_table > 0, 1), else_=0)), 0).label("freshness_tables"),
        )
        .join(m.MetaTable, m.MetaTable.schema_id == m.MetaSchema.id)
        .where(m.MetaSchema.datasource_id == datasource_id, m.MetaTable.status != "deprecated")
    )
    if schema:
        stmt = stmt.where(m.MetaSchema.name == schema)
    rows = (await db.execute(stmt.group_by(m.MetaSchema.name))).all()
    return {
        r.schema_name: {
            "table_total": int(r.table_total),
            "table_verified": int(r.table_verified),
            "column_total": int(r.column_total),
            "column_annotated": int(r.column_annotated),
            "freshness_tables": int(r.freshness_tables),
        }
        for r in rows
    }


async def verified_metric_by_schema(
    db: AsyncSession, datasource_id: int, schema: str = ""
) -> dict[str, dict[str, object]]:
    """schema → verified 指标数量与首条摘要（判定与展示分离，避免列举所有指标名）。"""
    stmt = (
        select(
            m.MetaMetric.schema_name,
            m.MetaMetric.name,
            m.MetaMetric.default_time_field,
            m.MetaMetric.dimensions,
        )
        .where(m.MetaMetric.datasource_id == datasource_id, m.MetaMetric.status == "verified")
        .order_by(m.MetaMetric.id)
    )
    if schema:
        stmt = stmt.where(m.MetaMetric.schema_name == schema)
    rows = (await db.execute(stmt)).all()
    result: dict[str, dict[str, object]] = {}
    for r in rows:
        current = result.get(r.schema_name)
        if current is None:
            result[r.schema_name] = {
                "count": 1,
                "name": r.name,
                "has_time": bool((r.default_time_field or "").strip()),
                "dimensions": list(r.dimensions or []),
            }
        else:
            current["count"] = int(current["count"]) + 1
    return result


async def verified_relation_schemas(db: AsyncSession, datasource_id: int, schema: str = "") -> set[str]:
    """存在 verified 关系边的 schema 集合（起点或终点表所属 schema 均算）。"""
    ft = sa.orm.aliased(m.MetaTable)
    fs = sa.orm.aliased(m.MetaSchema)
    tt = sa.orm.aliased(m.MetaTable)
    ts = sa.orm.aliased(m.MetaSchema)
    stmt = (
        select(fs.name.label("from_schema"), ts.name.label("to_schema"))
        .select_from(m.MetaRelation)
        .join(ft, ft.id == m.MetaRelation.from_table_id)
        .join(fs, fs.id == ft.schema_id)
        .join(tt, tt.id == m.MetaRelation.to_table_id)
        .join(ts, ts.id == tt.schema_id)
        .where(m.MetaRelation.datasource_id == datasource_id, m.MetaRelation.verified.is_(True))
    )
    if schema:
        stmt = stmt.where(sa.or_(fs.name == schema, ts.name == schema))
    rows = (await db.execute(stmt)).all()
    result: set[str] = set()
    for r in rows:
        result.add(r.from_schema)
        result.add(r.to_schema)
    return result
