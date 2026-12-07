"""PostgreSQL DSN 构造（仅限 db.postgres 内部使用）。

配置模块只负责读取环境变量；连接串由各客户端调用本模块构造。
"""

from __future__ import annotations

from urllib.parse import quote_plus

from shared.utils.secret import decrypt_secret


def build_dsn(host: str, port: int, user: str, password: str, database: str) -> str:
    """构造 asyncpg DSN；口令支持明文 / enc:<密文> / env:<变量名>。"""
    plain_password = decrypt_secret(password)
    if not plain_password:
        raise RuntimeError(f"数据库 {database} 的账号 {user} 口令为空")
    return (
        f"postgresql://{quote_plus(user)}:{quote_plus(plain_password)}"
        f"@{host}:{port}/{quote_plus(database)}"
    )


def to_async_dsn(dsn: str) -> str:
    """asyncpg DSN → SQLAlchemy asyncpg DSN。"""
    return dsn.replace("postgresql://", "postgresql+asyncpg://", 1)
