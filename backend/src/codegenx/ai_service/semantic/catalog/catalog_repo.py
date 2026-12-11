"""表信息数据访问：表/列/关系边及其派生统计（全 ORM）。

数据源与 schema 的身份真源在 db.postgres.dataset_catalog（DatasetConfig 目录），
本层只维护 meta_datasource 行的登记锚点与采集派生数据的查询；
管理端查询均为简单过滤/计数/关联，ORM 可清晰表达，不写裸 SQL；
写入按可写列拆标量参数（AsyncSession 由上层 service 传入，本层不 commit）。
不抛业务错误码、不做权限判断；查不到返回 None / 空集合，写操作返回是否命中。
"""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.postgres.tables import semantic as m


async def ensure_datasource(db: AsyncSession, name: str) -> int:
    """按名幂等登记数据源行（身份来自数据集目录），返回稳定 id 作 FK 锚点。"""
    res = await db.execute(select(m.MetaDatasource.id).where(m.MetaDatasource.name == name))
    existing = res.scalar_one_or_none()
    if existing is not None:
        return int(existing)
    entity = m.MetaDatasource(name=name)
    db.add(entity)
    await db.flush()
    return int(entity.id)


async def get_datasource(db: AsyncSession, datasource_id: int) -> m.MetaDatasource | None:
    return await db.get(m.MetaDatasource, datasource_id)


async def last_crawl_by_datasource(db: AsyncSession) -> dict[str, datetime]:
    """数据源名 → 最近采集时间（沿用原口径：表卡 updated_at 最大值近似）。"""
    rows = (
        await db.execute(
            select(m.MetaDatasource.name, sa.func.max(m.MetaTable.updated_at))
            .join(m.MetaSchema, m.MetaSchema.datasource_id == m.MetaDatasource.id)
            .join(m.MetaTable, m.MetaTable.schema_id == m.MetaSchema.id)
            .group_by(m.MetaDatasource.name)
        )
    ).all()
    return {name: ts for name, ts in rows if ts is not None}


async def table_total_by_schema(db: AsyncSession, datasource_name: str) -> dict[str, int]:
    """已采集 schema 名 → 非废弃表数（目录驱动 schema 清单的派生统计）。"""
    rows = (
        await db.execute(
            select(m.MetaSchema.name, sa.func.count(m.MetaTable.id))
            .outerjoin(
                m.MetaTable,
                sa.and_(m.MetaTable.schema_id == m.MetaSchema.id, m.MetaTable.status != "deprecated"),
            )
            .join(m.MetaDatasource, m.MetaDatasource.id == m.MetaSchema.datasource_id)
            .where(m.MetaDatasource.name == datasource_name)
            .group_by(m.MetaSchema.name)
        )
    ).all()
    # Row 不能直接 dict()（类型桩不认），按本文件 list_datasources 的同名写法解包
    return {name: int(ts) for name, ts in rows}


async def list_tables(db: AsyncSession, datasource_id: int, keyword: str = "", schema: str = "") -> list[sa.Row]:
    """表列表：关键词匹配表名/表注释，schema 过滤；已审核优先。"""
    conditions: list[sa.ColumnElement[bool]] = [m.MetaSchema.datasource_id == datasource_id]
    kw = keyword.strip()
    if kw:
        conditions.append(sa.or_(m.MetaTable.name.ilike(f"%{kw}%"), m.MetaTable.comment.ilike(f"%{kw}%")))
    schema_name = schema.strip()
    if schema_name:
        conditions.append(m.MetaSchema.name == schema_name)

    column_total = select(sa.func.count()).where(m.MetaColumn.table_id == m.MetaTable.id).scalar_subquery()
    column_annotated = (
        select(sa.func.count())
        .where(m.MetaColumn.table_id == m.MetaTable.id, m.MetaColumn.role != "unknown")
        .scalar_subquery()
    )
    rows = (
        await db.execute(
            select(
                m.MetaTable.id,
                m.MetaSchema.name.label("schema_name"),
                m.MetaTable.name,
                m.MetaTable.comment,
                m.MetaTable.business_desc,
                column_total.label("column_total"),
                column_annotated.label("column_annotated"),
            )
            .join(m.MetaSchema, m.MetaSchema.id == m.MetaTable.schema_id)
            .where(*conditions)
            .order_by(
                sa.case((m.MetaTable.status == "verified", 0), else_=1),
                m.MetaSchema.name,
                m.MetaTable.name,
            )
        )
    ).all()
    return list(rows)


async def list_table_columns(db: AsyncSession, table_id: int) -> list[sa.Row]:
    """单表列清单（管理端列标注弹窗消费的投影）。"""
    rows = (
        await db.execute(
            select(
                m.MetaColumn.id,
                m.MetaColumn.name,
                m.MetaColumn.data_type,
                m.MetaColumn.comment,
                m.MetaColumn.role,
                m.MetaColumn.default_agg,
                m.MetaColumn.synonyms,
                m.MetaColumn.value_domain,
            )
            .where(m.MetaColumn.table_id == table_id)
            .order_by(m.MetaColumn.ordinal, m.MetaColumn.name)
        )
    ).all()
    return list(rows)


async def list_datasource_columns(db: AsyncSession, datasource_id: int, schema: str = "") -> list[sa.Row]:
    """扁平列选项（指标表单选默认时间字段/维度用），只给名称与角色；schema 为空表示整库。"""
    stmt = (
        select(m.MetaColumn.name, m.MetaColumn.role)
        .join(m.MetaTable, m.MetaTable.id == m.MetaColumn.table_id)
        .join(m.MetaSchema, m.MetaSchema.id == m.MetaTable.schema_id)
        .where(m.MetaSchema.datasource_id == datasource_id, m.MetaTable.status != "deprecated")
        .order_by(m.MetaSchema.name, m.MetaTable.name, m.MetaColumn.ordinal, m.MetaColumn.name)
    )
    if schema:
        stmt = stmt.where(m.MetaSchema.name == schema)
    rows = (await db.execute(stmt)).all()
    return list(rows)


async def list_relations(db: AsyncSession, datasource_id: int, schema: str = "") -> list[sa.Row]:
    """关系边清单：起止表/schema 名称 join 出展示字段；schema 为空表示全部，否则起点或终点命中即返回。"""
    ft = sa.orm.aliased(m.MetaTable)
    fs = sa.orm.aliased(m.MetaSchema)
    tt = sa.orm.aliased(m.MetaTable)
    ts = sa.orm.aliased(m.MetaSchema)
    stmt = (
        select(
            m.MetaRelation.id,
            m.MetaRelation.rel_type,
            m.MetaRelation.confidence,
            m.MetaRelation.verified,
            m.MetaRelation.from_columns,
            m.MetaRelation.to_columns,
            fs.name.label("from_schema"),
            ft.name.label("from_table"),
            ts.name.label("to_schema"),
            tt.name.label("to_table"),
        )
        .join(ft, ft.id == m.MetaRelation.from_table_id)
        .join(fs, fs.id == ft.schema_id)
        .join(tt, tt.id == m.MetaRelation.to_table_id)
        .join(ts, ts.id == tt.schema_id)
        .where(m.MetaRelation.datasource_id == datasource_id)
        .order_by(m.MetaRelation.verified, m.MetaRelation.id)
    )
    if schema:
        stmt = stmt.where(sa.or_(fs.name == schema, ts.name == schema))
    rows = (await db.execute(stmt)).all()
    return list(rows)


async def update_table(
    db: AsyncSession, table_id: int, comment: str, business_desc: str, status: str | None = None
) -> bool:
    """更新表注释/业务描述；status 由 service 按业务规则推导，None 表示不变。"""
    values: dict[str, object] = {
        "comment": comment,
        "business_desc": business_desc,
        "updated_at": sa.func.now(),
    }
    if status is not None:
        values["status"] = status
    res = await db.execute(sa.update(m.MetaTable).where(m.MetaTable.id == table_id).values(**values))
    # asyncpg 驱动运行时返回 CursorResult（有 rowcount）；类型桩未标注，用 getattr 规避（同 trace/maintenance 先例）
    return int(getattr(res, "rowcount", 0) or 0) > 0


async def update_column(
    db: AsyncSession, column_id: int, role: str, default_agg: str, synonyms: list[str], value_domain: object
) -> bool:
    """整行覆盖列标注（前端每次保存提交完整标注单元）。"""
    res = await db.execute(
        sa.update(m.MetaColumn)
        .where(m.MetaColumn.id == column_id)
        .values(
            role=role,
            default_agg=default_agg,
            synonyms=synonyms,
            value_domain=value_domain,
            updated_at=sa.func.now(),
        )
    )
    return int(getattr(res, "rowcount", 0) or 0) > 0


async def set_relation_verified(db: AsyncSession, relation_id: int, verified: bool) -> bool:
    res = await db.execute(
        sa.update(m.MetaRelation)
        .where(m.MetaRelation.id == relation_id)
        .values(verified=verified, updated_at=sa.func.now())
    )
    return int(getattr(res, "rowcount", 0) or 0) > 0


async def batch_set_relation_verified(
    db: AsyncSession, datasource_id: int, verified: bool, relation_ids: list[int] | None = None
) -> int:
    """按数据源批量核验关系边；relation_ids 非空则只更新指定 id（仍限定数据源）。返回命中行数。"""
    conditions = [m.MetaRelation.datasource_id == datasource_id]
    if relation_ids:
        conditions.append(m.MetaRelation.id.in_(relation_ids))
    res = await db.execute(
        sa.update(m.MetaRelation)
        .where(*conditions)
        .values(verified=verified, updated_at=sa.func.now())
    )
    return int(getattr(res, "rowcount", 0) or 0)
