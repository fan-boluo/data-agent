"""PostgreSQL 公共业务库客户端（asyncpg，只读，按 db.schema 分池）。

数据集身份与展示信息的唯一真源在 dataset_catalog（DatasetConfig 目录）；
本模块只负责连接层：按目录登记项构造 DSN、维护连接池与只读查询执行。
未登记的数据集显式报错，不回退到系统库账号，避免账号混用。
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

import asyncpg

from db.postgres.dataset_catalog import BizDatasetConfig, get_dataset
from db.postgres.dataset_catalog import resolve as dataset_resolve
from db.postgres.dsn import build_dsn
from db.postgres.pool_cache import PoolCache
from shared import log
from shared.config.config import get_settings
from shared.utils.secret import decrypt_secret

DEFAULT_QUERY_TIMEOUT = 30
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")

_pool = PoolCache(command_timeout=DEFAULT_QUERY_TIMEOUT)


def build_dataset_dsn(dataset: BizDatasetConfig, db: str | None = None) -> str:
    """把数据集登记项构造为 DSN；口令为空时明确报错。"""
    raw_password = str(dataset.password_ref or "")
    if not decrypt_secret(raw_password):
        raise RuntimeError(
            f"数据集 {dataset.full_name} 的口令为空：请检查 backend/.env 中 {raw_password} 对应的环境变量"
        )
    return build_dsn(
        dataset.host,
        int(dataset.port),
        dataset.user,
        raw_password,
        db or dataset.db,
    )


def get_biz_dsn(db: str, schema: str = "") -> str:
    """按 db(+schema) 取业务库 DSN；未登记返回空串。"""
    dataset = get_dataset(db, schema)
    return build_dataset_dsn(dataset, db) if dataset is not None else ""


def business_dsn(business_db: str, schema: str = "") -> str:
    """查询链路使用的 DSN；未登记数据集显式报错。"""
    dataset = get_dataset(business_db, schema)
    if dataset is None:
        raise ValueError(f"未登记的业务数据集: {business_db}.{schema or '*'}")
    return build_dataset_dsn(dataset, business_db)


def _quote_ident(name: str) -> str:
    if not _IDENT_RE.match(name):
        raise ValueError(f"非法 schema 名: {name}")
    return f'"{name}"'


def _json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, (bytes, memoryview)):
        return bytes(value).hex()
    return value


def _to_rows(records: list[asyncpg.Record]) -> list[dict[str, Any]]:
    return [{key: _json_safe(value) for key, value in record.items()} for record in records]


async def get_pool(business_db: str, schema: str = "") -> asyncpg.Pool:
    """业务库连接池：按 database.schema 分池，同库不同账号不共用连接。"""
    s = get_settings()
    pool_key = f"business:{business_db}.{schema}" if schema else f"business:{business_db}"
    return await _pool.get(
        pool_key,
        business_dsn(business_db, schema),
        min_size=s.postgres_pool_min,
        max_size=s.postgres_pool_max,
        label=f"业务 PostgreSQL({business_db}.{schema or '*'})",
    )


@asynccontextmanager
async def transaction(db_name: str) -> AsyncIterator[asyncpg.Connection]:
    """业务库只读事务；db_name 形如 datasource.schema。"""
    dataset = dataset_resolve(db_name)
    if dataset is None:
        raise ValueError(f"业务库未指定或未登记: {db_name or '*'}")
    pool = await get_pool(dataset.db, dataset.schema)
    async with pool.acquire() as conn, conn.transaction(readonly=True):
        if dataset.schema:
            await conn.execute(f"SET LOCAL search_path TO {_quote_ident(dataset.schema)}, public")
        yield conn


async def _run(db_name: str, operation: str, sql: str, args: tuple[Any, ...], timeout_seconds: float) -> Any:
    async def _execute() -> Any:
        async with transaction(db_name) as conn:
            if operation == "fetch_all":
                return _to_rows(await conn.fetch(sql, *args))
            if operation == "fetchrow":
                row = await conn.fetchrow(sql, *args)
                return {key: _json_safe(value) for key, value in row.items()} if row else None
            if operation == "fetchval":
                return _json_safe(await conn.fetchval(sql, *args))
            return await conn.execute(sql, *args)

    try:
        return await asyncio.wait_for(_execute(), timeout=timeout_seconds)
    except TimeoutError:
        log.warning("业务库 PG 查询超时 ({}s): {}", timeout_seconds, sql[:120])
        raise


async def fetch_all(
    db_name: str,
    sql: str,
    *args: Any,
    timeout_seconds: float = DEFAULT_QUERY_TIMEOUT,
    max_rows: int | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = await _run(db_name, "fetch_all", sql, args, timeout_seconds)
    return rows[:max_rows] if max_rows is not None else rows


async def fetchrow(
    db_name: str,
    sql: str,
    *args: Any,
    timeout_seconds: float = DEFAULT_QUERY_TIMEOUT,
) -> dict[str, Any] | None:
    return await _run(db_name, "fetchrow", sql, args, timeout_seconds)


async def fetchval(
    db_name: str,
    sql: str,
    *args: Any,
    timeout_seconds: float = DEFAULT_QUERY_TIMEOUT,
) -> Any:
    return await _run(db_name, "fetchval", sql, args, timeout_seconds)


async def execute(
    db_name: str,
    sql: str,
    *args: Any,
    timeout_seconds: float = DEFAULT_QUERY_TIMEOUT,
) -> str:
    """在只读事务内执行语句；写操作会被数据库拒绝。"""
    return await _run(db_name, "execute", sql, args, timeout_seconds)


async def query(
    db_name: str,
    sql: str,
    *,
    schema: str = "",
    params: list[Any] | None = None,
    timeout_seconds: float = DEFAULT_QUERY_TIMEOUT,
) -> list[dict[str, Any]]:
    """兼容工具调用的查询入口；schema 非空时覆盖 db_name 中的 schema。"""
    target = f"{db_name}.{schema}" if schema and "." not in db_name else db_name
    return await fetch_all(target, sql, *(params or []), timeout_seconds=timeout_seconds)


async def close_pools() -> None:
    await _pool.close()
