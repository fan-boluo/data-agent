"""裸 SQL 通道公共实现（postgres_client / memory_client 共用）。

两个客户端对外的模块级 API（fetch/fetchrow/fetchval/execute/transaction）
保持不变，内部统一委托给 SqlChannel，消除重复实现。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

import asyncpg


class SqlChannel:
    """基于连接池的裸 SQL 执行器；池由外部提供（懒创建）。"""

    def __init__(self, get_pool: Callable[[], Awaitable[asyncpg.Pool]]) -> None:
        self._get_pool = get_pool

    async def fetch(self, sql: str, *args: Any) -> list[asyncpg.Record]:
        return await (await self._get_pool()).fetch(sql, *args)

    async def fetchrow(self, sql: str, *args: Any) -> asyncpg.Record | None:
        return await (await self._get_pool()).fetchrow(sql, *args)

    async def fetchval(self, sql: str, *args: Any) -> Any:
        return await (await self._get_pool()).fetchval(sql, *args)

    async def execute(self, sql: str, *args: Any) -> str:
        return await (await self._get_pool()).execute(sql, *args)

    @asynccontextmanager
    async def transaction(self, *, readonly: bool = False) -> AsyncIterator[asyncpg.Connection]:
        """同一连接内多语句原子提交；readonly=True 用于只读通道。"""
        pool = await self._get_pool()
        async with pool.acquire() as conn, conn.transaction(readonly=readonly):
            yield conn
