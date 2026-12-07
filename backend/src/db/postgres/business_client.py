"""PostgreSQL 公共业务库客户端（asyncpg，只读，按 db.schema 分池）。

PUBLIC_DATASETS 是业务数据集目录，同时登记各数据集专属只读账号的连接信息。
连接信息只保存在本模块，app_service / ai_service 不再构造 DSN。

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

from db.postgres.dsn import build_dsn
from db.postgres.pool_cache import PoolCache
from shared import log
from shared.config.config import get_settings
from shared.utils.secret import decrypt_secret

DEFAULT_QUERY_TIMEOUT = 30
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")

# 公共数据集（所有用户可见），agent 仅基于这些公共库做问答。
# db 即 PG database 名，schema 为该库下的业务 schema。
# user/password 为该数据集专属只读账号，每个账号仅能读对应 schema。
PUBLIC_DATASETS: list[dict[str, Any]] = [
    {
        "db": "business",
        "schema": "car_biz",
        "label": "车辆业务库（car_biz）",
        "host": "127.0.0.1",
        "port": 5432,
        "user": "boluo",
        "password": "env:DS_PWD_CAR_BIZ",
    },
    {
        "db": "business",
        "schema": "dvdrental",
        "label": "DVD 租赁库（dvdrental）",
        "host": "127.0.0.1",
        "port": 5432,
        "user": "boluoye",
        "password": "env:DS_PWD_DVD",
    },
    {
        "db": "tpcds_sf1",
        "schema": "public",
        "label": "TPC-DS SF1 数仓",
        "host": "127.0.0.1",
        "port": 5432,
        "user": "boluopi",
        "password": "env:DS_PWD_TPCDS",
    },
]

PUBLIC_SCHEMAS: list[str] = [f"{d['db']}.{d['schema']}" for d in PUBLIC_DATASETS]

_pool = PoolCache(command_timeout=DEFAULT_QUERY_TIMEOUT)


def get_dataset_config(db: str, schema: str = "") -> dict[str, Any] | None:
    """按 db(+schema) 精确匹配数据集；schema 为空时取该库首条（兼容旧调用）。"""
    if schema:
        return next(
            (d for d in PUBLIC_DATASETS if d["db"] == db and d["schema"] == schema),
            None,
        )
    return next((d for d in PUBLIC_DATASETS if d["db"] == db), None)


def build_dataset_dsn(dataset: dict[str, Any], db: str | None = None) -> str:
    """把业务数据集登记项构造为 DSN；口令为空时明确报错。"""
    raw_password = str(dataset.get("password") or "")
    if not decrypt_secret(raw_password):
        raise RuntimeError(
            f"数据集 {dataset['db']}.{dataset['schema']} 的口令为空："
            f"请检查 backend/.env 中 {raw_password} 对应的环境变量"
        )
    return build_dsn(
        str(dataset["host"]),
        int(dataset["port"]),
        str(dataset["user"]),
        raw_password,
        db or str(dataset["db"]),
    )


def get_biz_dsn(db: str, schema: str = "") -> str:
    """按 db(+schema) 取业务库 DSN；未登记返回空串。"""
    dataset = get_dataset_config(db, schema)
    return build_dataset_dsn(dataset, db) if dataset is not None else ""


def business_dsn(business_db: str, schema: str = "") -> str:
    """查询链路使用的 DSN；未登记数据集显式报错。"""
    dataset = get_dataset_config(business_db, schema)
    if dataset is None:
        raise ValueError(f"未登记的业务数据集: {business_db}.{schema or '*'}")
    return build_dataset_dsn(dataset, business_db)


def get_biz_dbname(value: str) -> str:
    """'business.car_biz' → 'business'；裸库名原样返回。"""
    raw = str(value or "").strip()
    return raw.split(".", 1)[0] if raw else ""


def get_schema_from_db(value: str) -> str:
    """'business.car_biz' → 'car_biz'；裸库名从目录反查首个 schema。"""
    raw = str(value or "").strip()
    if not raw:
        return ""
    if "." in raw:
        return raw.split(".", 1)[1]
    return next((d["schema"] for d in PUBLIC_DATASETS if d["db"] == raw), "")


def resolve_db_schema(db_name: str) -> tuple[str, str]:
    """解析 db 字段 → (database, schema)。"""
    if not db_name:
        return "", ""
    return get_biz_dbname(db_name), get_schema_from_db(db_name)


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
    datasource, schema = resolve_db_schema(db_name)
    if not datasource:
        raise ValueError("业务库未指定（db_name 为空）")
    pool = await get_pool(datasource, schema)
    async with pool.acquire() as conn, conn.transaction(readonly=True):
        if schema:
            await conn.execute(f"SET LOCAL search_path TO {_quote_ident(schema)}, public")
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
