"""项目×业务库授权（platform.app_dataset）数据访问。

只做查询/写入，不判断业务规则、不 commit；会话由上层 service 传入并负责事务边界。
"""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from db.postgres.tables.platform import AppDataset


async def list_rows(db: AsyncSession, app_id: str) -> list[AppDataset]:
    """列出项目全部授权记录，按 db+schema 排序。"""
    result = await db.execute(
        select(AppDataset)
        .where(AppDataset.app_id == app_id)
        .order_by(AppDataset.db_name, AppDataset.schema_name)
    )
    return list(result.scalars().all())


async def list_rows_by_app_ids(db: AsyncSession, app_ids: set[str]) -> list[AppDataset]:
    """批量查多个项目的授权记录（调用方按 app_id 分组）。"""
    if not app_ids:
        return []
    result = await db.execute(select(AppDataset).where(AppDataset.app_id.in_(app_ids)))
    return list(result.scalars().all())


async def query_allowed_pairs(db: AsyncSession, app_id: str) -> list[tuple[str, str]]:
    """直读项目授权的 (db_name, schema_name) 二元组（不去重，由调用方决定）。"""
    result = await db.execute(
        select(AppDataset.db_name, AppDataset.schema_name).where(AppDataset.app_id == app_id)
    )
    return [(row.db_name, row.schema_name) for row in result.all()]


def add(db: AsyncSession, app_id: str, db_name: str, schema_name: str, granted_by: str) -> None:
    """新增一条授权记录（调用方负责 flush/commit）。"""
    db.add(
        AppDataset(app_id=app_id, db_name=db_name, schema_name=schema_name, granted_by=granted_by)
    )


async def delete_by_app(db: AsyncSession, app_id: str) -> None:
    """删除项目全部授权记录（覆盖式更新前置步骤，调用方负责 commit）。"""
    await db.execute(delete(AppDataset).where(AppDataset.app_id == app_id))
