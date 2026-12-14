"""权限配置数据访问：角色数据范围 / 行列权限策略的列表与写入（全 ORM）。

不抛业务错误码、不做权限判断；同键命中则更新、否则插入。唯一键判重交由 service。
业务角色（biz_role / biz_user_role）已拆至 biz_role_repo。
运行期解析（表→策略→范围）复用本模块的 list_enabled_policies / list_scope_values。
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from db.postgres.tables import semantic as m


# ── 角色数据范围 ────────────────────────────────────────────────
async def list_role_scopes(
    db: AsyncSession,
    subject_type: str = "",
    keyword: str = "",
    datasource_id: int = 0,
    schema: str = "",
) -> list[m.RoleScope]:
    stmt = select(m.RoleScope)
    if subject_type:
        stmt = stmt.where(m.RoleScope.subject_type == subject_type)
    if keyword:
        pattern = f"%{keyword}%"
        stmt = stmt.where(sa.or_(m.RoleScope.subject_id.ilike(pattern), m.RoleScope.scope_dim.ilike(pattern)))
    if datasource_id:
        # B3 作用域隔离：0=全局范围，非 0 仅归属数据集可见；role 主体另受下方角色归属约束
        stmt = stmt.where(
            sa.or_(m.RoleScope.datasource_id == 0, m.RoleScope.datasource_id == datasource_id)
        )
    if datasource_id or schema:
        # role 主体绑定到业务角色，按角色归属过滤；user/all 主体是跨模式通用配置，始终保留
        role_ids = select(sa.cast(m.BizRole.id, sa.Text))
        if datasource_id:
            role_ids = role_ids.where(m.BizRole.datasource_id == datasource_id)
        if schema:
            role_ids = role_ids.where(sa.or_(m.BizRole.schema_name == schema, m.BizRole.schema_name == ""))
        stmt = stmt.where(
            sa.or_(
                m.RoleScope.subject_type != "role",
                sa.and_(m.RoleScope.subject_type == "role", m.RoleScope.subject_id.in_(role_ids)),
            )
        )
    return list(
        (await db.scalars(stmt.order_by(m.RoleScope.subject_type, m.RoleScope.subject_id, m.RoleScope.scope_dim))).all()
    )


async def get_role_scope(db: AsyncSession, subject_type: str, subject_id: str, scope_dim: str) -> m.RoleScope | None:
    return await db.scalar(
        select(m.RoleScope).where(
            m.RoleScope.subject_type == subject_type,
            m.RoleScope.subject_id == subject_id,
            m.RoleScope.scope_dim == scope_dim,
        )
    )


async def upsert_role_scope(
    db: AsyncSession,
    subject_type: str,
    subject_id: str,
    scope_dim: str,
    scope_type: str,
    scope_values: list[str],
    enabled: bool,
    datasource_id: int = 0,
) -> m.RoleScope:
    entity = await get_role_scope(db, subject_type, subject_id, scope_dim)
    if entity is None:
        entity = m.RoleScope(
            subject_type=subject_type,
            subject_id=subject_id,
            scope_dim=scope_dim,
        )
        db.add(entity)
    entity.datasource_id = int(datasource_id or 0)
    entity.scope_type = scope_type
    entity.scope_values = list(scope_values)
    entity.enabled = enabled
    entity.updated_at = sa.func.now()
    await db.flush()
    return entity


async def delete_role_scope(db: AsyncSession, subject_type: str, subject_id: str, scope_dim: str) -> bool:
    res = await db.execute(
        sa.delete(m.RoleScope).where(
            m.RoleScope.subject_type == subject_type,
            m.RoleScope.subject_id == subject_id,
            m.RoleScope.scope_dim == scope_dim,
        )
    )
    return int(getattr(res, "rowcount", 0) or 0) > 0


# ── 行权限策略 ──────────────────────────────────────────────────
async def list_row_policies(db: AsyncSession, datasource_id: int = 0, schema: str = "") -> list[m.MetaRowPolicy]:
    stmt = select(m.MetaRowPolicy)
    if datasource_id:
        stmt = stmt.where(m.MetaRowPolicy.datasource_id == datasource_id)
    if schema:
        stmt = stmt.where(m.MetaRowPolicy.schema_name == schema)
    return list(
        (
            await db.scalars(
                stmt.order_by(
                    m.MetaRowPolicy.datasource_id,
                    m.MetaRowPolicy.schema_name,
                    m.MetaRowPolicy.table_name,
                    m.MetaRowPolicy.scope_dim,
                )
            )
        ).all()
    )


async def get_row_policy(
    db: AsyncSession, datasource_id: int, schema: str, table: str, scope_dim: str
) -> m.MetaRowPolicy | None:
    return await db.scalar(
        select(m.MetaRowPolicy).where(
            m.MetaRowPolicy.datasource_id == datasource_id,
            m.MetaRowPolicy.schema_name == schema,
            m.MetaRowPolicy.table_name == table,
            m.MetaRowPolicy.scope_dim == scope_dim,
        )
    )


async def upsert_row_policy(
    db: AsyncSession,
    datasource_id: int,
    schema: str,
    table: str,
    scope_dim: str,
    scope_field: str,
    scope_type: str,
    required: bool,
    enabled: bool,
) -> m.MetaRowPolicy:
    entity = await get_row_policy(db, datasource_id, schema, table, scope_dim)
    if entity is None:
        entity = m.MetaRowPolicy(
            datasource_id=datasource_id,
            schema_name=schema,
            table_name=table,
            scope_dim=scope_dim,
        )
        db.add(entity)
    entity.scope_field = scope_field
    entity.scope_type = scope_type
    entity.required = required
    entity.enabled = enabled
    entity.updated_at = sa.func.now()
    await db.flush()
    return entity


async def delete_row_policy(db: AsyncSession, datasource_id: int, schema: str, table: str, scope_dim: str) -> bool:
    res = await db.execute(
        sa.delete(m.MetaRowPolicy).where(
            m.MetaRowPolicy.datasource_id == datasource_id,
            m.MetaRowPolicy.schema_name == schema,
            m.MetaRowPolicy.table_name == table,
            m.MetaRowPolicy.scope_dim == scope_dim,
        )
    )
    return int(getattr(res, "rowcount", 0) or 0) > 0


# ── 运行期解析（编译期查策略/范围，供 RowScope 实时解析复用）────────
async def list_enabled_policies(db: AsyncSession, datasource_id: int, schema: str, table: str) -> list[m.MetaRowPolicy]:
    """指定表的启用行权限策略；schema 为空表示不限 schema（库内唯一 schema 场景）。"""
    stmt = select(m.MetaRowPolicy).where(
        m.MetaRowPolicy.datasource_id == datasource_id,
        m.MetaRowPolicy.table_name == table,
        m.MetaRowPolicy.enabled.is_(True),
    )
    if schema:
        stmt = stmt.where(m.MetaRowPolicy.schema_name == schema)
    return list((await db.scalars(stmt.order_by(m.MetaRowPolicy.id))).all())


async def list_scope_values(
    db: AsyncSession,
    biz_role_ids: list[str],
    user_id: str,
    scope_dim: str,
    datasource_id: int = 0,
) -> list[m.RoleScope]:
    """主体命中该维度的所有启用范围：用户当前业务角色 / 用户本人 / 全体。

    subject_type='role' 的 subject_id 自 0014 起存 biz_role.id（字符串），
    由调用方实时查 biz_user_role 得到，不再使用 JWT 里的平台角色码。
    B3（0018）：datasource_id=0 的范围为全局兼容，非 0 仅归属数据集命中，
    避免 user/all 主体在不同数据集间串味。
    """
    stmt = select(m.RoleScope).where(
        m.RoleScope.scope_dim == scope_dim,
        m.RoleScope.enabled.is_(True),
        sa.or_(
            m.RoleScope.datasource_id == 0,
            m.RoleScope.datasource_id == int(datasource_id or 0),
        ),
        sa.or_(
            sa.and_(m.RoleScope.subject_type == "role", m.RoleScope.subject_id.in_(biz_role_ids)),
            sa.and_(m.RoleScope.subject_type == "user", m.RoleScope.subject_id == user_id),
            m.RoleScope.subject_type == "all",
        ),
    )
    return list((await db.scalars(stmt)).all())


# ── 列权限策略（0015：column_id 唯一坐标）──────────────────────
async def list_column_policies(db: AsyncSession, datasource_id: int = 0, schema: str = "") -> list[sa.Row]:
    """列策略列表：join 出 datasource/schema/table/column 名称供管理端展示。"""
    stmt = (
        select(
            m.MetaColumnPolicy,
            m.MetaSchema.datasource_id,
            m.MetaSchema.name.label("schema_name"),
            m.MetaTable.name.label("table_name"),
            m.MetaColumn.name.label("column_name"),
        )
        .join(m.MetaColumn, m.MetaColumn.id == m.MetaColumnPolicy.column_id)
        .join(m.MetaTable, m.MetaTable.id == m.MetaColumn.table_id)
        .join(m.MetaSchema, m.MetaSchema.id == m.MetaTable.schema_id)
    )
    if datasource_id:
        stmt = stmt.where(m.MetaSchema.datasource_id == datasource_id)
    if schema:
        stmt = stmt.where(m.MetaSchema.name == schema)
    rows = (await db.execute(stmt.order_by(m.MetaSchema.name, m.MetaTable.name, m.MetaColumn.name))).all()
    return list(rows)


async def list_effective_column_policies(
    db: AsyncSession,
    datasource_id: int,
    biz_role_ids: list[str],
    user_id: str,
) -> list[sa.Row]:
    """运行期生效的列策略：用户当前业务角色 / 用户本人 / 全体（enabled）。

    与行范围不同，列策略由 meta_column_policy 的 column_id 唯一坐标定位；
    role 主体仍由 biz_role.id 提供数据集隔离（0014）。返回行含列路径与版本时间。
    """
    stmt = (
        select(
            m.MetaColumnPolicy,
            m.MetaSchema.name.label("schema_name"),
            m.MetaTable.name.label("table_name"),
            m.MetaColumn.name.label("column_name"),
        )
        .join(m.MetaColumn, m.MetaColumn.id == m.MetaColumnPolicy.column_id)
        .join(m.MetaTable, m.MetaTable.id == m.MetaColumn.table_id)
        .join(m.MetaSchema, m.MetaSchema.id == m.MetaTable.schema_id)
        .where(
            m.MetaSchema.datasource_id == datasource_id,
            m.MetaColumnPolicy.enabled.is_(True),
            sa.or_(
                sa.and_(m.MetaColumnPolicy.subject_type == "role", m.MetaColumnPolicy.subject_id.in_(biz_role_ids)),
                sa.and_(m.MetaColumnPolicy.subject_type == "user", m.MetaColumnPolicy.subject_id == user_id),
                m.MetaColumnPolicy.subject_type == "all",
            ),
        )
    )
    return list((await db.execute(stmt)).all())


async def get_column_by_path(
    db: AsyncSession, datasource_id: int, schema: str, table: str, column: str
) -> m.MetaColumn | None:
    stmt = (
        select(m.MetaColumn)
        .join(m.MetaTable, m.MetaTable.id == m.MetaColumn.table_id)
        .join(m.MetaSchema, m.MetaSchema.id == m.MetaTable.schema_id)
        .where(
            m.MetaSchema.datasource_id == datasource_id,
            m.MetaSchema.name == schema,
            m.MetaTable.name == table,
            m.MetaColumn.name == column,
        )
    )
    return (await db.scalars(stmt)).first()


async def upsert_column_policy(
    db: AsyncSession,
    column_id: int,
    policy_type: str,
    mask_rule: str,
    subject_type: str,
    subject_id: str,
    enabled: bool,
) -> None:
    stmt = (
        pg_insert(m.MetaColumnPolicy)
        .values(
            column_id=column_id,
            policy_type=policy_type,
            mask_rule=mask_rule,
            subject_type=subject_type,
            subject_id=subject_id,
            enabled=enabled,
        )
        .on_conflict_do_update(
            index_elements=["column_id", "subject_type", "subject_id"],
            set_={
                "policy_type": policy_type,
                "mask_rule": mask_rule,
                "enabled": enabled,
                "updated_at": sa.func.now(),
            },
        )
    )
    await db.execute(stmt)


async def delete_column_policy(db: AsyncSession, column_id: int, subject_type: str, subject_id: str) -> bool:
    res = await db.execute(
        sa.delete(m.MetaColumnPolicy).where(
            m.MetaColumnPolicy.column_id == column_id,
            m.MetaColumnPolicy.subject_type == subject_type,
            m.MetaColumnPolicy.subject_id == subject_id,
        )
    )
    return int(getattr(res, "rowcount", 0) or 0) > 0
