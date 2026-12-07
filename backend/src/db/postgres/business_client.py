"""
PostgreSQL 业务库裸 SQL 通道（asyncpg，按库名分池）。

与 postgres_client.py 的分工：
  - postgres_client：元数据库（语义层 semantic / 记忆域 memory）池与裸 SQL；
  - 本模块：业务库（`datasource.schema` 形式）只读执行通道，供评测评分、取数等
    跨库只读场景使用；池按 datasource 库名分池，与元数据库池隔离；
  - 池类复用 postgres_client.PoolCache，关闭统一由 shutdown_postgres_engine() 触发。
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import quote_plus

import asyncpg

from db.postgres.postgres_client import PoolCache
from shared.config.config import get_settings

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")

# 业务库多池（key = business:<库名>）
_pool = PoolCache()


def _quote_ident(name: str) -> str:
    """schema 名安全校验后加双引号（禁止拼接任意标识符）。"""
    if not _IDENT_RE.match(name):
        raise ValueError(f"非法 schema 名: {name}")
    return f'"{name}"'


def business_dsn(business_db: str, schema: str = "") -> str:
    """业务库 DSN：按 db(+schema) 取该数据集专属只读账号。

    app_service.constants.PUBLIC_DATASETS 中未登记的数据集回退到 .env 的 POSTGRES_READONLY_*（兼容存量）。
    """
    from codegenx.app_service.constants import build_dataset_dsn, get_dataset_config

    dataset = get_dataset_config(business_db, schema)
    if dataset is not None:
        return build_dataset_dsn(dataset, business_db)
    # 兜底：未登记数据集沿用旧的单只读账号行为
    s = get_settings()
    return (
        "postgresql://"
        f"{quote_plus(s.postgres_readonly_user)}:{quote_plus(s.postgres_readonly_password)}"
        f"@{s.postgres_host}:{s.postgres_port}/{business_db}"
    )


async def get_business_pool(business_db: str, schema: str = "") -> asyncpg.Pool:
    """业务库连接池：按 db.schema 分池（同库不同 schema 用不同账号，池必须隔离）。"""
    s = get_settings()
    pool_key = f"business:{business_db}.{schema}" if schema else f"business:{business_db}"
    return await _pool.get(
        pool_key,
        business_dsn(business_db, schema),
        min_size=s.postgres_pool_min,
        max_size=s.postgres_pool_max,
        label=f"业务 PostgreSQL({business_db}.{schema or '*'})",
    )


async def close_business_pools() -> None:
    """关闭全部业务库池（幂等；测试/脚本收尾直接用）。"""
    await _pool.close()


@asynccontextmanager
async def business_transaction(db_name: str) -> AsyncIterator[asyncpg.Connection]:
    """业务库只读事务：db_name 形如 datasource.schema，schema 走事务级 search_path。

    用法：
        async with business_transaction("business.car_biz") as conn:
            await conn.fetch(sql)
    """
    from codegenx.app_service.constants import resolve_db_schema

    datasource, schema = resolve_db_schema(db_name)
    if not datasource:
        raise ValueError("业务库未指定（db_name 为空）")
    pool = await get_business_pool(datasource, schema)
    async with pool.acquire() as conn, conn.transaction(readonly=True):
        if schema:
            await conn.execute(f"SET LOCAL search_path TO {_quote_ident(schema)}, public")
        yield conn
