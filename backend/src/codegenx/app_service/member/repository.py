"""platform.app_member / user 数据访问：只做查询/写入，不判断业务规则、不 commit。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.postgres.tables.platform import AppMember, User


async def list_with_user(db: AsyncSession, app_id: str) -> list[tuple[AppMember, User]]:
    result = await db.execute(
        select(AppMember, User)
        .join(User, User.id == AppMember.user_id)
        .where(AppMember.app_id == app_id, AppMember.is_delete == 0)
        .order_by(AppMember.create_time.asc())
    )
    return [(member, user) for member, user in result.all()]


async def get_user_by_account(db: AsyncSession, account: str) -> User | None:
    result = await db.execute(select(User).where(User.user_account == account))
    return result.scalars().first()


async def get_user(db: AsyncSession, user_id: str) -> User | None:
    return await db.get(User, user_id)


async def get_users_by_ids(db: AsyncSession, user_ids: list[str]) -> dict[str, User]:
    if not user_ids:
        return {}
    result = await db.execute(select(User).where(User.id.in_(user_ids)))
    return {user.id: user for user in result.scalars()}


async def get_member(db: AsyncSession, app_id: str, user_id: str) -> AppMember | None:
    result = await db.execute(
        select(AppMember).where(AppMember.app_id == app_id, AppMember.user_id == user_id)
    )
    return result.scalars().first()


async def get_members_by_ids(db: AsyncSession, app_id: str, user_ids: list[str]) -> dict[str, AppMember]:
    if not user_ids:
        return {}
    result = await db.execute(
        select(AppMember).where(AppMember.app_id == app_id, AppMember.user_id.in_(user_ids))
    )
    return {member.user_id: member for member in result.scalars()}


def add(db: AsyncSession, app_id: str, user_id: str) -> None:
    db.add(AppMember(app_id=app_id, user_id=user_id))
