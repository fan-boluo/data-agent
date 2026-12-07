"""platform.app_database_account 数据访问。"""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from db.postgres.tables.platform import AppDatabaseAccount


async def get_by_app(db: AsyncSession, app_id: str) -> AppDatabaseAccount | None:
    return await db.get(AppDatabaseAccount, app_id)


async def get_by_schema(db: AsyncSession, schema_name: str) -> AppDatabaseAccount | None:
    """按 schema 名查登记记录（一个 schema 只允许登记给一个项目）。"""
    result = await db.execute(
        select(AppDatabaseAccount).where(AppDatabaseAccount.schema_name == schema_name)
    )
    return result.scalars().first()


def add(
    db: AsyncSession,
    app_id: str,
    schema_name: str,
    account_name: str,
    password_cipher: str,
    database_name: str,
) -> AppDatabaseAccount:
    row = AppDatabaseAccount(
        app_id=app_id,
        database_name=database_name,
        schema_name=schema_name,
        account_name=account_name,
        password_cipher=password_cipher,
    )
    db.add(row)
    return row


async def delete_by_app(db: AsyncSession, app_id: str) -> None:
    await db.execute(delete(AppDatabaseAccount).where(AppDatabaseAccount.app_id == app_id))


async def list_all(db: AsyncSession) -> list[AppDatabaseAccount]:
    return list((await db.scalars(select(AppDatabaseAccount))).all())
