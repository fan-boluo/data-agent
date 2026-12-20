"""表卡数据访问：meta_table 的清单与人工维护（全 ORM）。

表注释/业务描述由管理员直接维护（保存即置 verified），角色/值域标注属列，
见 column 子包。查询均为简单过滤/计数/关联，ORM 可清晰表达，不写裸 SQL；
写入按可写列拆标量参数（AsyncSession 由上层 service 传入，本层不 commit）。
不抛业务错误码、不做权限判断；查不到返回 None / 空集合，写操作返回是否命中。
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.postgres.tables import semantic as m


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
    return int(getattr(res, "rowcount", 0) or 0) > 0
