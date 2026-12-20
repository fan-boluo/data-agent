"""列卡数据访问：meta_column 的标注维护与编译期定向读取（全 ORM）。

管理端查询为简单过滤/投影；编译期按名称/角色读取 ColumnCard（含 schema/表状态/主键），
供门禁做名称解析与 JOIN 规划。查询均 ORM 表达，不写裸 SQL；
写入按可写列拆标量参数（AsyncSession 由上层 service 传入，本层不 commit）。
不抛业务错误码、不做权限判断；查不到返回 None / 空集合，写操作返回是否命中。
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from codegenx.ai_service.semantic.readiness.freshness import FRESHNESS_COLUMN_NAMES
from codegenx.ai_service.semantic.semantic_meta import ColumnCard, QueryWhitelist
from db.postgres.tables import semantic as m

_FRESHNESS_LOWER = {name.lower() for name in FRESHNESS_COLUMN_NAMES}


def _card(row: sa.Row) -> ColumnCard:
    """列卡联表行 → ColumnCard（编译期形状，与 gates 消费方对齐）。"""
    col = row.MetaColumn
    return ColumnCard(
        id=int(col.id),
        table_id=int(col.table_id),
        schema=row.schema_name or "",
        table=row.table_name or "",
        name=col.name,
        data_type=col.data_type or "",
        ordinal=int(col.ordinal or 0),
        role=col.role or "unknown",
        default_agg=col.default_agg or "",
        value_domain=col.value_domain,
        synonyms=tuple(col.synonyms or ()),
        primary_key=tuple(row.primary_key or ()),
        table_status=row.table_status or "draft",
    )


def _card_query():
    """列卡联表查询骨架：列 + schema 名 + 表名 + 表主键/状态（排废弃表）。"""
    return (
        select(
            m.MetaColumn,
            m.MetaSchema.name.label("schema_name"),
            m.MetaTable.name.label("table_name"),
            m.MetaTable.primary_key.label("primary_key"),
            m.MetaTable.status.label("table_status"),
        )
        .select_from(m.MetaColumn)
        .join(m.MetaTable, m.MetaTable.id == m.MetaColumn.table_id)
        .join(m.MetaSchema, m.MetaSchema.id == m.MetaTable.schema_id)
        .where(
            m.MetaSchema.datasource_id == sa.bindparam("ds_id"),
            m.MetaTable.status != "deprecated",
        )
    )


# ═══════════════════════════════════════════════════════════
# 管理端
# ═══════════════════════════════════════════════════════════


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


# ═══════════════════════════════════════════════════════════
# 编译期定向读取（按 name 精确匹配；-index 层由 gates 缓存）
# ═══════════════════════════════════════════════════════════


async def match_by_name(db: AsyncSession, datasource_id: int, name: str) -> list[ColumnCard]:
    """按列名/synonym 精确匹配（大小写不敏感），verified 表优先。

    两步定向查询：先按列名命中，未命中才按 synonym 命中，均带 datasource 与废弃表过滤；
    不在 Python 侧扫全表。synonym 用 unnest Exists（数组元素大小写不敏感）。
    """
    key = str(name or "").strip().lower()
    if not key:
        return []
    base = _card_query().params(ds_id=datasource_id).where(sa.func.lower(m.MetaColumn.name) == key)
    exact = (
        await db.execute(base.order_by(sa.case((m.MetaTable.status == "verified", 0), else_=1), m.MetaColumn.id))
    ).all()
    if exact:
        return [_card(r) for r in exact]

    syn_exists = sa.text(
        "EXISTS (SELECT 1 FROM unnest(semantic.meta_column.synonyms) AS u(arr) WHERE lower(u.arr) = :syn_match)"
    ).bindparams(syn_match=key)
    synonym_rows = (
        await db.execute(
            _card_query()
            .params(ds_id=datasource_id)
            .where(syn_exists)
            .order_by(sa.case((m.MetaTable.status == "verified", 0), else_=1), m.MetaColumn.id)
        )
    ).all()
    return [_card(r) for r in synonym_rows]


async def list_names(db: AsyncSession, datasource_id: int, role: str = "") -> list[str]:
    """候选名清单（门禁歧义提示）：role 为空取全部列名，否则只取该角色。"""
    stmt = (
        select(m.MetaColumn.name)
        .join(m.MetaTable, m.MetaTable.id == m.MetaColumn.table_id)
        .join(m.MetaSchema, m.MetaSchema.id == m.MetaTable.schema_id)
        .where(m.MetaSchema.datasource_id == datasource_id, m.MetaTable.status != "deprecated")
    )
    if role:
        stmt = stmt.where(m.MetaColumn.role == role)
    rows = (await db.execute(stmt)).all()
    return sorted({str(r.name) for r in rows if r.name})


async def table_names(db: AsyncSession, datasource_id: int) -> list[str]:
    """已登记表名清单（门禁识别 intent 是否夹带物理对象名）。"""
    rows = (
        await db.execute(
            select(m.MetaTable.name)
            .join(m.MetaSchema, m.MetaSchema.id == m.MetaTable.schema_id)
            .where(m.MetaSchema.datasource_id == datasource_id, m.MetaTable.status != "deprecated")
        )
    ).all()
    return [str(r.name) for r in rows]


async def table_schemas(db: AsyncSession, datasource_id: int) -> dict[str, str]:
    """表名 → schema 名映射（门禁优先表上下文、叶子来源表反解）。"""
    rows = (
        await db.execute(
            select(m.MetaTable.name, m.MetaSchema.name)
            .join(m.MetaSchema, m.MetaSchema.id == m.MetaTable.schema_id)
            .where(m.MetaSchema.datasource_id == datasource_id, m.MetaTable.status != "deprecated")
        )
    ).all()
    return {str(name): str(schema) for name, schema in rows if name}


async def primary_key(db: AsyncSession, datasource_id: int, schema: str, table: str) -> list[str]:
    """基表主键（明细查询补主键列）。"""
    row = (
        await db.execute(
            select(m.MetaTable.primary_key)
            .join(m.MetaSchema, m.MetaSchema.id == m.MetaTable.schema_id)
            .where(
                m.MetaSchema.datasource_id == datasource_id,
                m.MetaSchema.name == schema,
                m.MetaTable.name == table,
            )
        )
    ).first()
    return list(row.primary_key or ()) if row else []


async def freshness_column_rows(db: AsyncSession, datasource_id: int, tables: list[tuple[str, str]]) -> list[sa.Row]:
    """涉及表内命中约定批次列的行（大小写不敏感，排废弃表；新鲜度探测目标来源）。

    tables 为 [(schema, table)]；schema 名过滤可省（表名在本数据源内歧义时由
    service 按优先级取一列）。查不到返回空列表，不抛业务异常。
    """
    table_names = [t for _, t in tables if t]
    if not table_names:
        return []
    schema_names = [s for s, _ in tables if s]
    stmt = (
        select(
            m.MetaSchema.name.label("schema_name"),
            m.MetaTable.name.label("table_name"),
            m.MetaColumn.name.label("column_name"),
            m.MetaColumn.ordinal.label("ordinal"),
        )
        .join(m.MetaTable, m.MetaTable.id == m.MetaColumn.table_id)
        .join(m.MetaSchema, m.MetaSchema.id == m.MetaTable.schema_id)
        .where(
            m.MetaSchema.datasource_id == datasource_id,
            m.MetaTable.status != "deprecated",
            sa.func.lower(m.MetaColumn.name).in_(sorted(_FRESHNESS_LOWER)),
            m.MetaTable.name.in_(table_names),
        )
    )
    if schema_names:
        stmt = stmt.where(m.MetaSchema.name.in_(schema_names))
    return list((await db.execute(stmt)).all())


async def whitelist(db: AsyncSession, datasource_id: int) -> QueryWhitelist:
    """T3 白名单（列坐标 + 列名；关系边侧表由 relation service 提供后合并）。"""
    col_rows = await db.execute(
        select(
            m.MetaSchema.name.label("schema_name"),
            m.MetaTable.name.label("table_name"),
            m.MetaColumn.name.label("column_name"),
        )
        .join(m.MetaTable, m.MetaTable.id == m.MetaColumn.table_id)
        .join(m.MetaSchema, m.MetaSchema.id == m.MetaTable.schema_id)
        .where(m.MetaSchema.datasource_id == datasource_id, m.MetaTable.status != "deprecated")
    )
    tables: set[tuple[str, str]] = set()
    table_names: set[str] = set()
    columns: set[str] = set()
    for schema_name, table_name, column_name in col_rows.all():
        if table_name:
            tables.add((str(schema_name or "").strip().lower(), str(table_name).strip().lower()))
            table_names.add(str(table_name).strip().lower())
        if column_name:
            columns.add(str(column_name).strip().lower())
    return QueryWhitelist(tables=frozenset(tables), table_names=frozenset(table_names), columns=frozenset(columns))
