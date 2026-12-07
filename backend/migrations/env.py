"""PG 侧统一 alembic 环境：挂 Core metadata，DSN 取应用 PG 配置。

约定：
  1. 受管范围 = metadata 中已声明的表；库中未声明的表（traces / agent.* / semantic.*）
     autogenerate 不会误判为"多余表"去 drop，可按域逐步纳管；
  2. 版本表 = telemetry.alembic_version_pg（ini 中配置，这里透传）；
  3. 连接用 asyncpg 异步引擎（复用应用依赖，不额外引入 psycopg2）。
"""

from __future__ import annotations

import asyncio
import sys
from logging.config import fileConfig
from pathlib import Path

import sqlalchemy as sa
from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

# backend/src 加入 sys.path（env.py 位于 backend/migrations/，cwd 无关）
BACKEND_SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(BACKEND_SRC))

from db.postgres.postgres_client import postgres_dsn  # noqa: E402
from db.postgres.tables import agent_params  # noqa: E402
from db.postgres.tables import platform as platform_models  # noqa: E402
from db.postgres.tables import telemetry as eval_models  # noqa: E402

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# diff 基准：合并各 schema 已声明的 Core metadata
# telemetry（评测域）+ agent（平台资源授权）+ platform（账号/项目/成员/业务库授权）
target_metadata = sa.MetaData()
for _meta in (eval_models.metadata, agent_params.metadata, platform_models.metadata):
    for _table in _meta.tables.values():
        _table.tometadata(target_metadata)


def _table_key(schema: str | None, name: str) -> str:
    """metadata.tables 的键形式：schema.table 或 table。"""
    return f"{schema}.{name}" if schema else name


def include_object(obj, name, type_, reflected, compare_to) -> bool:
    """autogenerate 范围：只处理 metadata 已声明的表，其余表原样不动。"""
    if type_ == "table":
        return _table_key(obj.schema, name) in target_metadata.tables
    if type_ in ("index", "unique_constraint", "foreign_key_constraint"):
        table = obj.table
        return _table_key(table.schema, table.name) in target_metadata.tables
    return True


def _version_table_kwargs() -> dict:
    """透传 ini 中的专用版本表配置（默认 alembic_version）。"""
    return {
        "version_table": config.get_main_option("version_table") or "alembic_version",
        "version_table_schema": config.get_main_option("version_table_schema") or None,
    }


def run_migrations_offline() -> None:
    """offline 模式：只生成 SQL 不连库（--sql 用法）。"""
    context.configure(
        url=postgres_dsn().replace("postgresql://", "postgresql+asyncpg://", 1),
        target_metadata=target_metadata,
        literal_binds=True,
        include_object=include_object,
        dialect_opts={"paramstyle": "named"},
        **_version_table_kwargs(),
    )
    with context.begin_transaction():
        context.run_migrations()


def _do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_object=include_object,
        include_schemas=True,  # 表挂在 telemetry schema，必须开启多 schema 对比
        compare_type=True,
        compare_server_default=True,
        **_version_table_kwargs(),
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    """online 模式：asyncpg 异步连接执行迁移。"""
    url = postgres_dsn().replace("postgresql://", "postgresql+asyncpg://", 1)
    engine = async_engine_from_config(
        {"sqlalchemy.url": url}, prefix="sqlalchemy.", poolclass=pool.NullPool
    )
    async with engine.connect() as connection:
        await connection.run_sync(_do_run_migrations)
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
