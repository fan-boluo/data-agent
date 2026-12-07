"""记忆域裸 SQL 通道（asyncpg）。

与系统元数据库同实例，但使用独立连接池，避免聊天写入和提炼 Worker 的
高频短事务影响语义检索。连接参数来自 POSTGRES_*，池参数来自
POSTGRES_MEMORY_POOL_*。SQL 执行方法复用 sql_channel.SqlChannel。
"""

from __future__ import annotations

import asyncpg

from db.postgres.dsn import build_dsn
from db.postgres.pool_cache import PoolCache
from db.postgres.sql_channel import SqlChannel
from shared.config.config import get_settings

_pool = PoolCache()


def memory_dsn() -> str:
    s = get_settings()
    return build_dsn(s.postgres_host, s.postgres_port, s.postgres_user, s.postgres_password, s.postgres_db)


async def get_pool() -> asyncpg.Pool:
    s = get_settings()
    return await _pool.get(
        "memory",
        memory_dsn(),
        min_size=s.postgres_memory_pool_min,
        max_size=s.postgres_memory_pool_max,
        label=f"记忆域 PostgreSQL({s.postgres_host}:{s.postgres_port}/{s.postgres_db})",
    )


_channel = SqlChannel(get_pool)

fetch = _channel.fetch
fetchrow = _channel.fetchrow
fetchval = _channel.fetchval
execute = _channel.execute
transaction = _channel.transaction


async def close_pool() -> None:
    await _pool.close()
