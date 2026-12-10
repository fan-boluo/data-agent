"""role 子包数据访问：角色定义 / 用户-角色绑定 / 成员查询，不判业务规则、不 commit。

成员来源约定（与 constants.py 保持一致）：
  - user：隐式角色，全部未删除用户；
  - admin：沿用 platform.user.user_role，不落绑定表；
  - 其它角色（project_admin / biz_db_admin / 业务角色）：user_role 绑定表。
"""

from __future__ import annotations

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from codegenx.user_service.role.role_enum import UserRole
from db.postgres.tables.platform import Role, User
from db.postgres.tables.platform import UserRole as UserRoleTable
from shared.utils.id_utils import generate_role_id


def base_role_query() -> Select:
    return select(Role).where(Role.is_delete == 0)


async def list_roles(db: AsyncSession) -> list[Role]:
    stmt = base_role_query().order_by(Role.create_time.asc(), Role.id.asc())
    return list((await db.scalars(stmt)).all())


async def get_role_by_code(db: AsyncSession, role_code: str) -> Role | None:
    return await db.scalar(base_role_query().where(Role.role_code == role_code))


async def get_role_by_id(db: AsyncSession, role_id: str) -> Role | None:
    return await db.scalar(base_role_query().where(Role.id == role_id))


async def exists_role_id(db: AsyncSession, role_id: str) -> bool:
    return bool(await db.scalar(select(Role.id).where(Role.id == role_id)))


async def generate_unique_role_id(db: AsyncSession) -> str:
    """生成 role_xxxx 前缀 ID，撞主键时重试（最多 5 次）。"""
    for _ in range(5):
        new_id = generate_role_id()
        if not await exists_role_id(db, new_id):
            return new_id
    return ""


def add_role(
    db: AsyncSession,
    role_id: str,
    role_code: str,
    role_name: str,
    role_type: str,
    description: str | None,
) -> Role:
    role = Role(
        id=role_id,
        role_code=role_code,
        role_name=role_name,
        role_type=role_type,
        description=description,
    )
    db.add(role)
    return role


def _member_select(role_code: str, role_id: str) -> Select:
    if role_code == UserRole.USER:
        return select(User).where(User.is_delete == 0)
    if role_code == UserRole.ADMIN:
        return select(User).where(User.is_delete == 0, User.user_role == UserRole.ADMIN)
    return (
        select(User)
        .join(UserRoleTable, UserRoleTable.user_id == User.id)
        .where(UserRoleTable.role_id == role_id, UserRoleTable.is_delete == 0, User.is_delete == 0)
    )


async def count_members(db: AsyncSession, role_code: str, role_id: str) -> int:
    stmt = _member_select(role_code, role_id).subquery()
    return int(await db.scalar(select(func.count()).select_from(stmt)) or 0)


async def list_members(db: AsyncSession, role_code: str, role_id: str) -> list[User]:
    stmt = _member_select(role_code, role_id).order_by(User.create_time.desc())
    return list((await db.scalars(stmt)).all())


async def get_user_by_id(db: AsyncSession, user_id: str) -> User | None:
    return await db.scalar(select(User).where(User.id == user_id, User.is_delete == 0))


async def get_binding(db: AsyncSession, user_id: str, role_id: str) -> UserRoleTable | None:
    """含逻辑删除记录，便于重新授予时恢复。"""
    return await db.scalar(select(UserRoleTable).where(UserRoleTable.user_id == user_id, UserRoleTable.role_id == role_id))


def add_binding(db: AsyncSession, user_id: str, role_id: str) -> UserRoleTable:
    binding = UserRoleTable(user_id=user_id, role_id=role_id)
    db.add(binding)
    return binding


async def has_active_role_by_code(db: AsyncSession, user_id: str, role_code: str) -> bool:
    """判断用户是否实际持有某角色（含 admin 的旧字段口径）。"""
    if role_code == UserRole.ADMIN:
        user = await get_user_by_id(db, user_id)
        return user is not None and user.user_role == UserRole.ADMIN
    stmt = (
        select(func.count())
        .select_from(UserRoleTable)
        .join(Role, Role.id == UserRoleTable.role_id)
        .where(
            UserRoleTable.user_id == user_id,
            UserRoleTable.is_delete == 0,
            Role.is_delete == 0,
            Role.role_code == role_code,
        )
    )
    return bool(await db.scalar(stmt))


async def list_role_codes_by_user(db: AsyncSession, user_id: str) -> list[str]:
    """用户持有的新角色编码（不含 user/admin 旧字段角色）。"""
    stmt = (
        select(Role.role_code)
        .join(UserRoleTable, UserRoleTable.role_id == Role.id)
        .where(UserRoleTable.user_id == user_id, UserRoleTable.is_delete == 0, Role.is_delete == 0)
    )
    return list((await db.scalars(stmt)).all())
