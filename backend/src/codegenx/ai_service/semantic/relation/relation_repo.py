"""关系边数据访问：meta_relation 的核验维护与编译期 verified 边读取（全 ORM）。

管理端查询为起止表/schema 名称 join 投影；编译期按数据源加载 verified 边供 JOIN 规划；
写入按可写列拆标量参数（AsyncSession 由上层 service 传入，本层不 commit）。
不抛业务错误码、不做权限判断；查不到返回 None / 空集合，写操作返回是否命中。
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from codegenx.ai_service.semantic.semantic_meta import QueryWhitelist, RelationEdge
from db.postgres.tables import semantic as m


def _join_tables():
    """关系边四表别名：起止表 + 起止 schema（关系边只取 verified，排除废弃表）。"""
    ft = sa.orm.aliased(m.MetaTable)
    fs = sa.orm.aliased(m.MetaSchema)
    tt = sa.orm.aliased(m.MetaTable)
    ts = sa.orm.aliased(m.MetaSchema)
    return ft, fs, tt, ts


async def list_relations(db: AsyncSession, datasource_id: int, schema: str = "") -> list[sa.Row]:
    """关系边清单：起止表/schema 名称 join 出展示字段；schema 为空表示全部，否则起点或终点命中即返回。"""
    ft, fs, tt, ts = _join_tables()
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
        sa.update(m.MetaRelation).where(*conditions).values(verified=verified, updated_at=sa.func.now())
    )
    return int(getattr(res, "rowcount", 0) or 0)


# ═══════════════════════════════════════════════════════════
# 编译期定向读取
# ═══════════════════════════════════════════════════════════


async def verified_edges(db: AsyncSession, datasource_id: int) -> list[RelationEdge]:
    """verified 关系边（JOIN 图）；排除废弃表，置信度降序供 BFS 优先走高置信边。"""
    ft, fs, tt, ts = _join_tables()
    rows = (
        await db.execute(
            select(
                m.MetaRelation,
                ft.name.label("from_table"),
                fs.name.label("from_schema"),
                tt.name.label("to_table"),
                ts.name.label("to_schema"),
            )
            .join(ft, ft.id == m.MetaRelation.from_table_id)
            .join(fs, fs.id == ft.schema_id)
            .join(tt, tt.id == m.MetaRelation.to_table_id)
            .join(ts, ts.id == tt.schema_id)
            .where(
                m.MetaRelation.datasource_id == datasource_id,
                m.MetaRelation.verified.is_(True),
                ft.status != "deprecated",
                tt.status != "deprecated",
            )
            .order_by(m.MetaRelation.confidence.desc(), m.MetaRelation.id)
        )
    ).all()
    return [
        RelationEdge(
            id=int(rel.id),
            from_schema=row.from_schema or "",
            from_table=row.from_table or "",
            to_schema=row.to_schema or "",
            to_table=row.to_table or "",
            from_columns=tuple(rel.from_columns or ()),
            to_columns=tuple(rel.to_columns or ()),
            rel_type=rel.rel_type or "declared",
            confidence=float(rel.confidence or 0.0),
            verified=bool(rel.verified),
        )
        for (rel, row) in ((r[0], r) for r in rows)
    ]


async def whitelist_tables(db: AsyncSession, datasource_id: int) -> QueryWhitelist:
    """T3 白名单的关系边侧（两侧表坐标与表名）。"""
    ft, fs, tt, ts = _join_tables()
    rows = await db.execute(
        select(fs.name, ft.name, ts.name, tt.name)
        .select_from(m.MetaRelation)
        .join(ft, ft.id == m.MetaRelation.from_table_id)
        .join(fs, fs.id == ft.schema_id)
        .join(tt, tt.id == m.MetaRelation.to_table_id)
        .join(ts, ts.id == tt.schema_id)
        .where(
            m.MetaRelation.datasource_id == datasource_id,
            m.MetaRelation.verified.is_(True),
            ft.status != "deprecated",
            tt.status != "deprecated",
        )
    )
    tables: set[tuple[str, str]] = set()
    table_names: set[str] = set()
    for from_schema, from_table, to_schema, to_table in rows.all():
        for schema, table in ((from_schema, from_table), (to_schema, to_table)):
            if table:
                tables.add((str(schema or "").strip().lower(), str(table).strip().lower()))
                table_names.add(str(table).strip().lower())
    return QueryWhitelist(tables=frozenset(tables), table_names=frozenset(table_names))
