"""role 子包数据访问：角色定义 / 用户-角色绑定 / 成员查询，不判业务规则、不 commit。

角色唯一来源：platform.user_role 绑定表（含 user/admin 等所有角色）。
"""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from db.postgres.tables.platform import Role, User
from db.postgres.tables.platform import UserRole as UserRoleTable


def base_role_query() -> Select:
    return select(Role).where(Role.is_delete == 0)


async def list_roles(db: AsyncSession) -> list[Role]:
    stmt = base_role_query().order_by(Role.id.asc())
    return list((await db.scalars(stmt)).all())


async def get_role_by_code(db: AsyncSession, role_code: str) -> Role | None:
    return await db.scalar(base_role_query().where(Role.role_code == role_code))


async def get_role_by_id(db: AsyncSession, role_id: int) -> Role | None:
    return await db.scalar(base_role_query().where(Role.id == role_id))


def add_role(
    db: AsyncSession,
    role_code: str,
    role_name: str,
    role_type: str,
    description: str | None,
) -> Role:
    role = Role(
        role_code=role_code,
        role_name=role_name,
        role_type=role_type,
        description=description,
    )
    db.add(role)
    return role


def list_members_stmt(role_id: int) -> Select:
    return (
        select(User)
        .join(UserRoleTable, UserRoleTable.user_id == User.id)
        .where(UserRoleTable.role_id == role_id, UserRoleTable.is_delete == 0, User.is_delete == 0)
    )


async def list_members(db: AsyncSession, role_id: int) -> list[User]:
    stmt = list_members_stmt(role_id).order_by(User.create_time.desc())
    return list((await db.scalars(stmt)).all())


async def get_user_by_id(db: AsyncSession, user_id: str) -> User | None:
    return await db.scalar(select(User).where(User.id == user_id, User.is_delete == 0))


async def get_binding(db: AsyncSession, user_id: str, role_id: int) -> UserRoleTable | None:
    """含逻辑删除记录，便于重新授予时恢复。"""
    return await db.scalar(
        select(UserRoleTable).where(UserRoleTable.user_id == user_id, UserRoleTable.role_id == role_id)
    )


def add_binding(db: AsyncSession, user_id: str, role_id: int) -> UserRoleTable:
    binding = UserRoleTable(user_id=user_id, role_id=role_id)
    db.add(binding)
    return binding


async def grant_role_by_code(db: AsyncSession, user_id: str, role_code: str) -> bool:
    """按角色编码授予（不存在则跳过），不 commit。返回是否实际写入。"""
    role = await get_role_by_code(db, role_code)
    if role is None:
        return False
    binding = await get_binding(db, user_id, role.id)
    if binding is None:
        add_binding(db, user_id, role.id)
        return True
    if binding.is_delete == 1:
        binding.is_delete = 0
        return True
    return False


async def has_active_role_by_code(db: AsyncSession, user_id: str, role_code: str) -> bool:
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
    stmt = (
        select(Role.role_code)
        .join(UserRoleTable, UserRoleTable.role_id == Role.id)
        .where(
            UserRoleTable.user_id == user_id,
            UserRoleTable.is_delete == 0,
            Role.is_delete == 0,
        )
        .order_by(Role.id.asc())
    )
    return list((await db.scalars(stmt)).all())


async def list_role_codes_by_users(db: AsyncSession, user_ids: list[str]) -> dict[str, list[str]]:
    """批量取用户角色编码，避免用户分页列表 N+1 查询。"""
    result: dict[str, list[str]] = defaultdict(list)
    if not user_ids:
        return result
    stmt = (
        select(UserRoleTable.user_id, Role.role_code)
        .join(Role, Role.id == UserRoleTable.role_id)
        .where(
            UserRoleTable.user_id.in_(user_ids),
            UserRoleTable.is_delete == 0,
            Role.is_delete == 0,
        )
        .order_by(Role.id.asc())
    )
    rows = (await db.execute(stmt)).all()
    for user_id, role_code in rows:
        result[str(user_id)].append(str(role_code))
    return result
