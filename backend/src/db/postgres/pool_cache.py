"""asyncpg 连接池缓存：db.postgres 内系统库/记忆域/业务库客户端共用。

项目库（project_client）已改为短连接，不再经过本缓存。
"""

from __future__ import annotations

import asyncio

import asyncpg

from shared import log

DEFAULT_COMMAND_TIMEOUT = 30


class PoolCache:
    """按 key 懒加载连接池；双检锁保证并发下只创建一次。"""

    def __init__(self, *, command_timeout: float = DEFAULT_COMMAND_TIMEOUT) -> None:
        self._pools: dict[str, asyncpg.Pool] = {}
        self._lock = asyncio.Lock()
        self._command_timeout = command_timeout

    async def get(
        self,
        key: str,
        dsn: str,
        *,
        min_size: int,
        max_size: int,
        label: str,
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
        """关闭指定 key 的池；key 为空关闭全部（幂等）。"""
        for pool_key in [key] if key else list(self._pools):
            pool = self._pools.pop(pool_key, None)
            if pool is not None:
                await pool.close()
                log.info("PostgreSQL 连接池已关闭: {}", pool_key)
