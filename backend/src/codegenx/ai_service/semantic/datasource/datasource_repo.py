"""数据源/模式数据访问：meta_datasource 与 meta_schema（全 ORM）。

数据源与 schema 的身份真源在 db.postgres.dataset_catalog（DatasetConfig 目录），
本层只维护 meta_datasource 行的登记锚点与采集派生数据的查询；
查询均为简单过滤/计数/关联，ORM 可清晰表达，不写裸 SQL；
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


async def get_enabled_by_name(db: AsyncSession, name: str) -> m.MetaDatasource | None:
    """按名取已启用数据源行；未登记或停用返回 None（业务判断留给 service）。"""
    res = await db.execute(
        select(m.MetaDatasource.id, m.MetaDatasource.name).where(
            m.MetaDatasource.name == name, m.MetaDatasource.enabled.is_(True)
        )
    )
    return res.first()


async def list_enabled(db: AsyncSession, limit: int | None = None) -> list[m.MetaDatasource]:
    """已启用数据源行（id 升序）；limit 供唯一性预判（只取前 2 即可判多）。"""
    stmt = (
        select(m.MetaDatasource.id, m.MetaDatasource.name)
        .where(m.MetaDatasource.enabled.is_(True))
        .order_by(m.MetaDatasource.id)
    )
    if limit is not None:
        stmt = stmt.limit(limit)
    return list((await db.execute(stmt)).all())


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
    return {name: int(total) for name, total in rows}
