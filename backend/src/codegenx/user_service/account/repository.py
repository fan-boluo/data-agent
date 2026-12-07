"""platform.user 数据访问：只做查询/写入，不判断业务规则、不 commit。"""

from __future__ import annotations

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from db.postgres.tables.platform import User
from shared.utils.id_utils import generate_user_id


def base_query() -> Select:
    return select(User).where(User.is_delete == 0)


async def get_by_id(db: AsyncSession, user_id: str) -> User | None:
    return await db.scalar(base_query().where(User.id == user_id))


async def exists_id(db: AsyncSession, user_id: str) -> bool:
    return bool(await db.scalar(select(User.id).where(User.id == user_id)))


async def generate_unique_id(db: AsyncSession) -> str:
    """生成 user_xxxx 前缀 ID，撞主键时重试（最多 5 次）。"""
    for _ in range(5):
        new_id = generate_user_id()
        if not await exists_id(db, new_id):
            return new_id
    return ""


async def count_account(db: AsyncSession, account: str) -> int:
    stmt = base_query().where(User.user_account == account)
    return int(await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)


async def get_by_account(db: AsyncSession, account: str, password: str | None = None) -> User | None:
    stmt = base_query().where(User.user_account == account)
    if password is not None:
        stmt = stmt.where(User.user_password == password)
    return await db.scalar(stmt)


def add(
    db: AsyncSession,
    user_id: str,
    user_account: str,
    encrypted_password: str,
    user_name: str,
    user_role: str,
    user_profile: str | None = None,
) -> User:
    user = User(
        id=user_id,
        user_account=user_account,
        user_password=encrypted_password,
        user_name=user_name,
        user_profile=user_profile,
        user_role=user_role,
    )
    db.add(user)
    return user


async def page(
    db: AsyncSession,
    stmt: Select,
    page_num: int,
    page_size: int,
) -> tuple[list[User], int]:
    count = await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    paged = await db.scalars(stmt.offset((page_num - 1) * page_size).limit(page_size))
    return list(paged.all()), int(count)
