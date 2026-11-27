"""
PostgreSQL 异步连接池（asyncpg）。

用途：语义层元数据真源（semantic schema）读写 + pgvector 检索。
业务数仓连接不经过本模块，由 semantic/catalog 的数据源注册单独管理。
"""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import quote_plus

import asyncpg

from shared import log
from shared.config.config import get_settings

DEFAULT_COMMAND_TIMEOUT = 30


class PoolCache:
    """asyncpg 连接池缓存：按 key 懒加载，双检锁保证并发只建一次。

    元数据库单池、记忆域单池、业务库按库名多池共用本类，
    池参数只在 get() 内归一（min>=1、max>=min），避免各处重复建池代码。
    """

    def __init__(self, *, command_timeout: float = DEFAULT_COMMAND_TIMEOUT) -> None:
        self._pools: dict[str, asyncpg.Pool] = {}
        self._lock = asyncio.Lock()
        self._command_timeout = command_timeout

    async def get(
        self, key: str, dsn: str, *, min_size: int, max_size: int, label: str,
    ) -> asyncpg.Pool:
        pool = self._pools.get(key)
        if pool is None:
            async with self._lock:
                pool = self._pools.get(key)
                if pool is None:
                    min_size = max(1, min_size)
                    pool = await asyncpg.create_pool(
                        dsn=dsn,
                        min_size=min_size,
                        max_size=max(min_size, max_size),
                        command_timeout=self._command_timeout,
                    )
                    self._pools[key] = pool
                    log.info("{} 连接池已创建（{}~{}）", label, min_size, max_size)
        return pool

    async def close(self, key: str | None = None) -> None:
        """关闭指定 key 的池；key 为空关闭全部（均幂等）。"""
        for k in ([key] if key else list(self._pools)):
            pool = self._pools.pop(k, None)
            if pool is not None:
                await pool.close()
                log.info("PostgreSQL 连接池已关闭: {}", k)


# 进程级连接池（懒加载：启动阶段不建连，避免配置缺失导致启动失败）
_pool = PoolCache()


def postgres_dsn() -> str:
    """应用 PG 元数据库 DSN（凭据全部来自 .env）。"""
    s = get_settings()
    return (
        "postgresql://"
        f"{quote_plus(s.postgres_user)}:{quote_plus(s.postgres_password)}"
        f"@{s.postgres_host}:{s.postgres_port}/{s.postgres_db}"
    )

def postgres_business(business_db:str) -> str:
    """业务库PG"""
    s = get_settings()
    return (
        "postgresql://"
        f"{quote_plus(s.postgres_user)}:{quote_plus(s.postgres_password)}"
        f"@{s.postgres_host}:{s.postgres_port}/{business_db}"
    )

async def get_postgres_pool() -> asyncpg.Pool:
    s = get_settings()
    return await _pool.get(
        "semantic",
        postgres_dsn(),
        min_size=s.postgres_pool_min,
        max_size=s.postgres_pool_max,
        label=f"语义层 PostgreSQL({s.postgres_host}:{s.postgres_port}/{s.postgres_db})",
    )


async def fetch(sql: str, *args: Any) -> list[asyncpg.Record]:
    pool = await get_postgres_pool()
    return await pool.fetch(sql, *args)


async def fetchrow(sql: str, *args: Any) -> asyncpg.Record | None:
    pool = await get_postgres_pool()
    return await pool.fetchrow(sql, *args)


async def fetchval(sql: str, *args: Any) -> Any:
    pool = await get_postgres_pool()
    return await pool.fetchval(sql, *args)


async def execute(sql: str, *args: Any) -> str:
    pool = await get_postgres_pool()
    return await pool.execute(sql, *args)


async def close_postgres_pool() -> None:
    await _pool.close("semantic")


class PostgresClient:
    """兼容既有占位类：按需取池，不持有连接。"""

    async def shutdown(self) -> None:
        await close_postgres_pool()


async def shutdown_postgres_engine() -> None:
    """语义层与记忆域两个池一并释放（各自幂等）。"""
    await _pool.close()


# ===========================================================================
# 记忆域连接池（agent.*：agent_memory / chat_message 等）
# 与语义层分池：聊天写入与提炼 Worker 是高频短事务，独立池避免互相饿死。
# ===========================================================================


async def get_memory_pool() -> asyncpg.Pool:
    """记忆域连接池（懒加载）。"""
    s = get_settings()
    return await _pool.get(
        "memory",
        postgres_dsn(),
        min_size=s.postgres_memory_pool_min,
        max_size=s.postgres_memory_pool_max,
        label=f"记忆域 PostgreSQL({s.postgres_host}:{s.postgres_port}/{s.postgres_db})",
    )


async def memory_fetch(sql: str, *args: Any) -> list[asyncpg.Record]:
    pool = await get_memory_pool()
    return await pool.fetch(sql, *args)


async def memory_fetchrow(sql: str, *args: Any) -> asyncpg.Record | None:
    pool = await get_memory_pool()
    return await pool.fetchrow(sql, *args)


async def memory_fetchval(sql: str, *args: Any) -> Any:
    pool = await get_memory_pool()
    return await pool.fetchval(sql, *args)


async def memory_execute(sql: str, *args: Any) -> str:
    pool = await get_memory_pool()
    return await pool.execute(sql, *args)


@asynccontextmanager
async def memory_transaction() -> AsyncIterator[asyncpg.Connection]:
    """记忆域事务：同一连接内多语句原子提交（如「写记忆 + 推进水位」）。

    用法：
        async with memory_transaction() as conn:
            await conn.execute(...)
    """
    pool = await get_memory_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            yield conn


async def close_memory_pool() -> None:
    await _pool.close("memory")
