"""权限配置数据访问：业务角色 / role_scope / 行列权限策略的列表与写入（全 ORM）。

不抛业务错误码、不做权限判断；同键命中则更新、否则插入。唯一键判重交由 service。
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from db.postgres.tables import semantic as m
from db.postgres.tables.platform import User as PlatformUser


# ── 业务角色（0014：与 platform 系统角色分治）────────────────────
async def platform_user_exists(db: AsyncSession, user_id: str) -> bool:
    """校验平台账号存在（用户身份仍归 platform，语义层只逻辑引用其 id）。"""
    return (
        await db.scalar(select(PlatformUser.id).where(PlatformUser.id == user_id, PlatformUser.is_delete == 0))
        is not None
    )


async def list_biz_roles(
    db: AsyncSession, datasource_id: int = 0, keyword: str = "", enabled_only: bool = False
) -> list[m.BizRole]:
    stmt = select(m.BizRole)
    if datasource_id:
        stmt = stmt.where(m.BizRole.datasource_id == datasource_id)
    if enabled_only:
        stmt = stmt.where(m.BizRole.enabled.is_(True))
    if keyword:
        pattern = f"%{keyword}%"
        stmt = stmt.where(sa.or_(m.BizRole.role_code.ilike(pattern), m.BizRole.role_name.ilike(pattern)))
    return list((await db.scalars(stmt.order_by(m.BizRole.datasource_id, m.BizRole.role_code))).all())


async def get_biz_role(db: AsyncSession, biz_role_id: int) -> m.BizRole | None:
    return await db.scalar(select(m.BizRole).where(m.BizRole.id == biz_role_id))


async def get_biz_role_by_code(db: AsyncSession, datasource_id: int, role_code: str) -> m.BizRole | None:
    return await db.scalar(
        select(m.BizRole).where(m.BizRole.datasource_id == datasource_id, m.BizRole.role_code == role_code)
    )


async def upsert_biz_role(
    db: AsyncSession,
    datasource_id: int,
    role_code: str,
    role_name: str,
    description: str,
    enabled: bool,
) -> m.BizRole:
    """同数据源内按 role_code 覆盖（唯一键 datasource_id+role_code）。"""
    entity = await get_biz_role_by_code(db, datasource_id, role_code)
    if entity is None:
        entity = m.BizRole(datasource_id=datasource_id, role_code=role_code)
        db.add(entity)
    entity.role_name = role_name
    entity.description = description
    entity.enabled = enabled
    entity.updated_at = sa.func.now()
    await db.flush()
    return entity


async def delete_biz_role(db: AsyncSession, biz_role_id: int) -> bool:
    """删角色并级联清理绑定/范围（role_scope 无 FK，按 subject_id 显式删）。"""
    entity = await get_biz_role(db, biz_role_id)
    if entity is None:
        return False
    sid = str(entity.id)
    await db.execute(sa.delete(m.RoleScope).where(m.RoleScope.subject_type == "role", m.RoleScope.subject_id == sid))
    await db.execute(sa.delete(m.BizUserRole).where(m.BizUserRole.biz_role_id == biz_role_id))
    await db.delete(entity)
    await db.flush()
    return True


async def list_biz_role_ids_by_user(db: AsyncSession, user_id: str) -> list[str]:
    """用户当前持有的启用业务角色 id（字符串），供 role_scope 主体匹配。"""
    stmt = (
        select(m.BizRole.id)
        .join(m.BizUserRole, m.BizUserRole.biz_role_id == m.BizRole.id)
        .where(m.BizUserRole.user_id == user_id, m.BizRole.enabled.is_(True))
        .order_by(m.BizRole.id)
    )
    return [str(row) for row in (await db.scalars(stmt)).all()]


async def biz_role_versions_by_user(db: AsyncSession, user_id: str) -> list[object]:
    """权限版本用：命中绑定的 biz_role / biz_user_role 最新更新时间。"""
    stmt = (
        select(m.BizRole.updated_at, m.BizUserRole.updated_at)
        .join(m.BizUserRole, m.BizUserRole.biz_role_id == m.BizRole.id)
        .where(m.BizUserRole.user_id == user_id, m.BizRole.enabled.is_(True))
    )
    rows = (await db.execute(stmt)).all()
    return [ts for row in rows for ts in (row[0], row[1])]


async def list_biz_role_members(db: AsyncSession, biz_role_id: int) -> list[str]:
    stmt = select(m.BizUserRole.user_id).where(m.BizUserRole.biz_role_id == biz_role_id)
    return list((await db.scalars(stmt.order_by(m.BizUserRole.user_id))).all())


async def add_biz_role_member(db: AsyncSession, biz_role_id: int, user_id: str) -> None:
    stmt = select(m.BizUserRole).where(m.BizUserRole.biz_role_id == biz_role_id, m.BizUserRole.user_id == user_id)
    if await db.scalar(stmt) is not None:
        return
    db.add(m.BizUserRole(biz_role_id=biz_role_id, user_id=user_id))
    await db.flush()


async def remove_biz_role_member(db: AsyncSession, biz_role_id: int, user_id: str) -> None:
    await db.execute(
        sa.delete(m.BizUserRole).where(m.BizUserRole.biz_role_id == biz_role_id, m.BizUserRole.user_id == user_id)
    )
    await db.flush()


# ── 角色数据范围 ────────────────────────────────────────────────
async def list_role_scopes(db: AsyncSession, subject_type: str = "", keyword: str = "") -> list[m.RoleScope]:
    stmt = select(m.RoleScope)
    if subject_type:
        stmt = stmt.where(m.RoleScope.subject_type == subject_type)
    if keyword:
        pattern = f"%{keyword}%"
        stmt = stmt.where(sa.or_(m.RoleScope.subject_id.ilike(pattern), m.RoleScope.scope_dim.ilike(pattern)))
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
) -> m.RoleScope:
    entity = await get_role_scope(db, subject_type, subject_id, scope_dim)
    if entity is None:
        entity = m.RoleScope(
            subject_type=subject_type,
            subject_id=subject_id,
            scope_dim=scope_dim,
        )
        db.add(entity)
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
) -> list[m.RoleScope]:
    """主体命中该维度的所有启用范围：用户当前业务角色 / 用户本人 / 全体。

    subject_type='role' 的 subject_id 自 0014 起存 biz_role.id（字符串），
    由调用方实时查 biz_user_role 得到，不再使用 JWT 里的平台角色码。
    """
    stmt = select(m.RoleScope).where(
        m.RoleScope.scope_dim == scope_dim,
        m.RoleScope.enabled.is_(True),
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
