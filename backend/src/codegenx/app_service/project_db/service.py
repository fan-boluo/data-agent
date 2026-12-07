"""用户项目库业务用例：账号登记、schema 管理与项目表查询。

连接本身只由 db.postgres.project_client 提供；本模块负责读写
platform.app_database_account 并执行项目相关 SQL。

账号口令以 platform.app_database_account.password_cipher 为唯一来源：
建项目和存量回填只登记账号名/schema/database，口令留空；运维创建好
PostgreSQL 账号后，把该账号的真实口令（明文或 enc: 密文）写入表中。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from codegenx.app_service.project_db import repository as account_repo
from db.postgres import postgres_client, project_client
from shared.config.config import get_settings


@dataclass(frozen=True)
class ProjectCredentials:
    database: str
    schema: str
    account: str
    password_cipher: str


def validate_schema_name(schema: str) -> str:
    """校验项目 schema 名；允许存量中文名，DDL 统一转义双引号。"""
    value = str(schema or "").strip()
    if not value or "\x00" in value or len(value.encode("utf-8")) > 63:
        raise ValueError(f"非法项目 schema 名: {schema}")
    return value


def _quote_ident(name: str) -> str:
    return '"' + validate_schema_name(name).replace('"', '""') + '"'


_PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9_]+$")

def account_name(app_id: str) -> str:
    """按 user_<app_id> 规则生成项目账号名。"""
    project_id = str(app_id or "").strip()
    if not _PROJECT_ID_RE.match(project_id):
        raise ValueError(f"非法项目 ID: {app_id}")
    return f"{get_settings().postgres_project_user_prefix}{project_id}"

def build_credentials(app_id: str, schema: str) -> ProjectCredentials:
    """新项目登记：账号按 user_<app_id> 生成，口令留空由运维建账号后填入。"""
    settings = get_settings()
    return ProjectCredentials(
        database=settings.postgres_project_db,
        schema=validate_schema_name(schema),
        account=account_name(app_id),
        password_cipher="",
    )


async def get_credentials(db: AsyncSession, app_id: str) -> ProjectCredentials:
    """读取项目账号登记；未登记时明确报错，不再回退统一口令。"""
    row = await account_repo.get_by_app(db, app_id)
    if row is None:
        raise RuntimeError(
            f"项目 {app_id} 未登记数据库账号：请先在 platform.app_database_account "
            "登记 schema 与账号口令"
        )
    return ProjectCredentials(
        database=row.database_name,
        schema=row.schema_name,
        account=row.account_name,
        password_cipher=row.password_cipher,
    )


def _ensure_password(app_id: str, credentials: ProjectCredentials) -> None:
    """口令未填时给出可操作提示，避免连接层抛模糊的口令为空。"""
    if not str(credentials.password_cipher or "").strip():
        raise RuntimeError(
            f"项目 {app_id} 的数据库账号 {credentials.account} 口令未登记："
            "请把该账号的真实口令（明文或 enc: 密文）写入 "
            "platform.app_database_account.password_cipher"
        )


def register(db: AsyncSession, app_id: str, credentials: ProjectCredentials) -> None:
    """登记项目账号（调用方负责 flush/commit）。"""
    account_repo.add(
        db,
        app_id,
        credentials.schema,
        credentials.account,
        credentials.password_cipher,
        credentials.database,
    )


async def remove_registration(db: AsyncSession, app_id: str) -> None:
    await account_repo.delete_by_app(db, app_id)


async def create_schema(schema: str) -> None:
    """用系统库管理账号创建项目 schema（幂等）。"""
    await postgres_client.execute(f"CREATE SCHEMA IF NOT EXISTS {_quote_ident(schema)}")


async def schema_exists(schema: str) -> bool:
    """检查项目库中该 schema 是否已物理存在（建项目失败补偿时判断是否为本次新建）。"""
    return bool(
        await postgres_client.fetchval(
            "SELECT 1 FROM information_schema.schemata WHERE schema_name = $1",
            validate_schema_name(schema),
        )
    )


async def drop_schema(schema: str) -> None:
    """删除项目 schema（仅用于建项目失败的补偿回退，IF EXISTS 幂等）。"""
    await postgres_client.execute(f"DROP SCHEMA IF EXISTS {_quote_ident(schema)}")


async def list_tables(db: AsyncSession, app_id: str) -> list[dict[str, str]]:
    """列出项目 schema 下的表；使用项目账号连接。"""
    credentials = await get_credentials(db, app_id)
    if not credentials.schema:
        return []
    _ensure_password(app_id, credentials)
    async with project_client.connection(
        credentials.account,
        credentials.password_cipher,
        credentials.database,
    ) as conn:
        rows = await conn.fetch(
            "SELECT table_name AS name FROM information_schema.tables "
            "WHERE table_schema = $1 AND table_type = 'BASE TABLE' "
            "ORDER BY table_name",
            validate_schema_name(credentials.schema),
        )
    return [{"name": row["name"], "type": "table"} for row in rows]
