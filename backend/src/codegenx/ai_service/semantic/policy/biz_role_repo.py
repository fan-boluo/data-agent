"""业务角色数据访问：biz_role / biz_user_role 的列表、写入与运行期角色查询（全 ORM）。

与 platform 系统角色分治（0014）：业务角色存 semantic.biz_role，用户身份仍归 platform，
本模块只逻辑引用 platform.user.id；不抛业务错误码、不做权限判断，唯一键判重交由 service。

运行期 helper（list_biz_role_ids_by_user / biz_role_versions_by_user）供
semantic.policy.permission_service 实时解析权限，不取 JWT 快照。
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.postgres.tables import semantic as m
from db.postgres.tables.platform import User as PlatformUser


async def platform_user_exists(db: AsyncSession, user_id: str) -> bool:
    """校验平台账号存在（用户身份仍归 platform，语义层只逻辑引用其 id）。"""
    return (
        await db.scalar(select(PlatformUser.id).where(PlatformUser.id == user_id, PlatformUser.is_delete == 0))
        is not None
    )


async def list_biz_roles(
    db: AsyncSession,
    datasource_id: int = 0,
    keyword: str = "",
    enabled_only: bool = False,
    schema_name: str = "",
) -> list[m.BizRole]:
    stmt = select(m.BizRole)
    if datasource_id:
        stmt = stmt.where(m.BizRole.datasource_id == datasource_id)
    if schema_name:
        # 归属该模式，或不限模式（存量数据 schema_name='' 始终可见）
        stmt = stmt.where(sa.or_(m.BizRole.schema_name == schema_name, m.BizRole.schema_name == ""))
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
    schema_name: str = "",
) -> m.BizRole:
    """同数据源内按 role_code 覆盖（唯一键 datasource_id+role_code）。"""
    entity = await get_biz_role_by_code(db, datasource_id, role_code)
    if entity is None:
        entity = m.BizRole(datasource_id=datasource_id, role_code=role_code)
        db.add(entity)
    entity.role_name = role_name
    entity.schema_name = schema_name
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
