"""系统元数据库裸 SQL 通道（asyncpg）。

只连接系统元数据库 postgres，账号来自 POSTGRES_*。记忆域使用独立的
memory_client（同实例、独立池隔离负载）；ORM 使用 orm_session；业务库、
项目库各有自己的客户端。
"""

from __future__ import annotations

import asyncpg

from db.postgres.dsn import build_dsn
from db.postgres.pool_cache import PoolCache
from db.postgres.sql_channel import SqlChannel
from shared.config.config import get_settings

_pool = PoolCache()


def system_dsn() -> str:
    """系统元数据库 DSN。"""
    s = get_settings()
    return build_dsn(s.postgres_host, s.postgres_port, s.postgres_user, s.postgres_password, s.postgres_db)


async def get_pool() -> asyncpg.Pool:
    """系统元数据库单一连接池。"""
    s = get_settings()
    return await _pool.get(
        "system",
        system_dsn(),
        min_size=s.postgres_pool_min,
        max_size=s.postgres_pool_max,
        label=f"系统元数据库 PostgreSQL({s.postgres_host}:{s.postgres_port}/{s.postgres_db})",
    )


_channel = SqlChannel(get_pool)

fetch = _channel.fetch
fetchrow = _channel.fetchrow
fetchval = _channel.fetchval
execute = _channel.execute
transaction = _channel.transaction


async def close_pool() -> None:
    await _pool.close()


async def shutdown_postgres_engine() -> None:
    """统一关闭全部 PostgreSQL 连接池/引擎（幂等）。"""
    from db.postgres.business_client import close_pools as close_business_pools
    from db.postgres.memory_client import close_pool as close_memory_pool
    from db.postgres.orm_session import dispose_engine

    await close_business_pools()
    await close_memory_pool()
    await close_pool()
    await dispose_engine()
