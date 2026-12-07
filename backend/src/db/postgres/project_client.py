"""用户项目库连接（asyncpg，短连接）。

项目库功能已冻结（不新增特性，仅支持用户自执行 SQL），调用频率低，
因此不再为每个项目维护常驻连接池：每次调用按需建连、用完即关，避免
连接池数量随项目数线性增长、大量空闲连接占满 PG 的 max_connections。
账号、口令密文、目标 schema 由 app_service 从 platform.app_database_account
读取后传入。
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg

from db.postgres.dsn import build_dsn
from db.postgres.pool_cache import DEFAULT_COMMAND_TIMEOUT
from shared.config.config import Settings, get_settings


def project_dsn(
    account: str, password: str, database: str,     settings: Settings | None = None
) -> str:
    """用户项目库 DSN：host/port 来自项目库独立配置，账密来自登记记录。"""
    s = settings or get_settings()
    return build_dsn(s.postgres_project_host, s.postgres_project_port, account, password, database)


@asynccontextmanager
async def connection(account: str, password: str, database: str) -> AsyncIterator[asyncpg.Connection]:
    """项目库短连接：按需建连，退出即关闭；命令超时沿用全局默认值。"""
    conn = await asyncpg.connect(
        project_dsn(account, password, database),
        command_timeout=DEFAULT_COMMAND_TIMEOUT,
    )
    try:
        yield conn
    finally:
        await conn.close()


async def fetch():
    ...
