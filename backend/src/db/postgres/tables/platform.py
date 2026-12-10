"""platform schema 表结构声明（平台账号、项目权限、角色与项目数据库账号）。

7 张表：
  - platform.user / platform.app / platform.app_member：原 MySQL 三表迁入，列名转 snake_case；
  - platform.app_dataset：项目→业务库授权（PUBLIC_DATASETS 的 db + schema）；
  - platform.app_database_account：项目 schema 对应的数据库账号登记；
  - platform.role / platform.user_role：角色定义与用户-角色多对多绑定。

表结构真源：init/pg_platform_schema.sql
约定：本文件是 platform schema 唯一声明处，alembic 与各业务域 ORM 共用这一份 metadata。
业务域 repository 统一从此处 import（from db.postgres.tables.platform import User/App/...），
不在业务域重复声明表，避免两份 metadata。

注意：
  - user 是 SQL 关键字，ORM 自动加引号，手写 SQL 必须写 platform."user"；
  - is_delete 保持 SMALLINT 的 0/1 语义，不转 boolean；
  - datetime → TIMESTAMPTZ；update_time 用 onupdate 补 PG 缺失的 ON UPDATE CURRENT_TIMESTAMP。
"""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from shared.models.orm_utils import now_default, tstz_column, utcnow


class PlatformBase(DeclarativeBase):
    """platform schema ORM 基类。"""

    metadata = sa.MetaData(schema="platform")


metadata = PlatformBase.metadata


# ------------------------------------------------------------
# platform.user：账号（原 MySQL user，口令仍为 MD5）
# ------------------------------------------------------------
class User(PlatformBase):
    """平台账号。"""

    __tablename__ = "user"
    __table_args__ = (
        sa.Index("uk_user_account", "user_account", unique=True),
        sa.Index("idx_user_name", "user_name"),
        {"comment": "平台账号（原 MySQL user）"},
    )

    id: Mapped[str] = mapped_column(sa.String(32), primary_key=True, comment="id（user_xxxx，服务层生成）")
    user_account: Mapped[str] = mapped_column(sa.String(256), nullable=False, comment="账号")
    user_password: Mapped[str] = mapped_column(sa.String(512), nullable=False, comment="密码（MD5，算法不变）")
    user_name: Mapped[str | None] = mapped_column(sa.String(256), nullable=True, comment="用户昵称")
    user_profile: Mapped[str | None] = mapped_column(sa.String(512), nullable=True, comment="用户简介")
    user_role: Mapped[str] = mapped_column(
        sa.String(256), nullable=False, default="user", server_default=sa.text("'user'"), comment="角色：user/admin"
    )
    edit_time: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, default=utcnow, server_default=now_default(), comment="编辑时间"
    )
    create_time: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, default=utcnow, server_default=now_default(), comment="创建时间"
    )
    update_time: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, default=utcnow, onupdate=utcnow, server_default=now_default(), comment="更新时间"
    )
    is_delete: Mapped[int] = mapped_column(
        sa.SMALLINT(), nullable=False, default=0, server_default=sa.text("0"), comment="是否删除：0/1"
    )


# ------------------------------------------------------------
# platform.app：项目（schema_name 是项目自建 schema 名，非业务库）
# ------------------------------------------------------------
class App(PlatformBase):
    """项目。属主即创建人（owner）。"""

    __tablename__ = "app"
    __table_args__ = (
        sa.Index("idx_app_name", "app_name"),
        sa.Index("idx_app_owner", "owner"),
        {"comment": "项目（原 MySQL app）"},
    )

    id: Mapped[str] = mapped_column(sa.String(32), primary_key=True, comment="id（app_xxxx，服务层生成）")
    app_name: Mapped[str] = mapped_column(sa.String(128), nullable=False, comment="项目名称")
    schema_name: Mapped[str | None] = mapped_column(
        sa.String(128), nullable=True, comment="项目自建 schema 名（analysis 库），非业务库"
    )
    owner: Mapped[str] = mapped_column(sa.String(32), nullable=False, comment="项目属主（user_xxxx）")
    create_time: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, default=utcnow, server_default=now_default(), comment="创建时间"
    )
    update_time: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, default=utcnow, onupdate=utcnow, server_default=now_default(), comment="更新时间"
    )
    is_delete: Mapped[int] = mapped_column(
        sa.SMALLINT(), nullable=False, default=0, server_default=sa.text("0"), comment="是否删除：0/1"
    )


# ------------------------------------------------------------
# platform.app_member：项目成员（只存普通成员，owner 由 app.owner 表达）
# ------------------------------------------------------------
class AppMember(PlatformBase):
    """项目成员：逻辑删除（is_delete=1），重新加入恢复原记录。"""

    __tablename__ = "app_member"
    __table_args__ = (
        sa.Index("uk_app_member_app_user", "app_id", "user_id", unique=True),
        sa.Index("idx_app_member_user", "user_id"),
        {"comment": "项目成员（只存普通成员，owner 由 app.owner 表达）"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, sa.Identity(), primary_key=True, comment="自增主键")
    app_id: Mapped[str] = mapped_column(sa.String(32), nullable=False, comment="项目 id（app_xxxx）")
    user_id: Mapped[str] = mapped_column(sa.String(32), nullable=False, comment="成员用户 id（user_xxxx）")
    create_time: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, default=utcnow, server_default=now_default(), comment="创建时间"
    )
    update_time: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, default=utcnow, onupdate=utcnow, server_default=now_default(), comment="更新时间"
    )
    is_delete: Mapped[int] = mapped_column(
        sa.SMALLINT(), nullable=False, default=0, server_default=sa.text("0"), comment="是否删除：0/1"
    )


# ------------------------------------------------------------
# platform.app_dataset：项目→业务库授权（db.schema）
# ------------------------------------------------------------
class AppDataset(PlatformBase):
    """项目可访问的业务库授权，与 PUBLIC_DATASETS 的 db + schema 一一对应。"""

    __tablename__ = "app_dataset"
    __table_args__ = (
        sa.Index("uk_app_dataset", "app_id", "db_name", "schema_name", unique=True),
        {"comment": "项目→业务库授权（db.schema）"},
    )

    # PG 方言下 BigInteger 主键默认 autoincrement=True → BIGSERIAL
    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True, autoincrement=True, comment="自增主键")
    app_id: Mapped[str] = mapped_column(sa.String(32), nullable=False, comment="项目 id（app_xxxx）")
    db_name: Mapped[str] = mapped_column(sa.String(64), nullable=False, comment="业务库 PG database 名")
    schema_name: Mapped[str] = mapped_column(sa.String(64), nullable=False, comment="业务库下 schema")
    granted_by: Mapped[str] = mapped_column(
        sa.String(32), nullable=False, default="", server_default=sa.text("''"), comment="授权操作人 user id"
    )
    create_time: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, default=utcnow, server_default=now_default(), comment="授权时间"
    )


# ------------------------------------------------------------
# platform.app_database_account：项目 schema 的数据库账号登记
# ------------------------------------------------------------
class AppDatabaseAccount(PlatformBase):
    """项目数据库账号：一个项目一个 schema、一个 user_<app_id> 账号。"""

    __tablename__ = "app_database_account"
    __table_args__ = (
        sa.Index("uk_app_database_account_name", "account_name", unique=True),
        {
            "comment": "项目数据库账号登记（口令密文，账号由运维创建）",
        },
    )

    app_id: Mapped[str] = mapped_column(sa.String(32), primary_key=True, comment="项目 ID（app_xxxx）")
    database_name: Mapped[str] = mapped_column(
        sa.String(64), nullable=False, server_default=sa.text("'analysis'"), comment="项目库 PG database 名"
    )
    schema_name: Mapped[str] = mapped_column(sa.String(128), nullable=False, comment="项目 schema 名")
    account_name: Mapped[str] = mapped_column(sa.String(63), nullable=False, comment="数据库账号（user_<app_id>）")
    password_cipher: Mapped[str] = mapped_column(sa.Text(), nullable=False, comment="口令密文（enc:...）")
    create_time: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, default=utcnow, server_default=now_default(), comment="创建时间"
    )
    update_time: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, default=utcnow, onupdate=utcnow, server_default=now_default(), comment="更新时间"
    )


# ------------------------------------------------------------
# platform.role：角色定义（内置角色 + 业务角色）
# ------------------------------------------------------------
class Role(PlatformBase):
    """角色定义：内置角色不可删除，业务角色可新增。"""

    __tablename__ = "role"
    __table_args__ = (
        sa.Index("uk_role_code", "role_code", unique=True),
        {"comment": "角色定义（内置角色 + 业务角色）"},
    )

    id: Mapped[str] = mapped_column(sa.String(32), primary_key=True, comment="id（role_xxxx，服务层生成）")
    role_code: Mapped[str] = mapped_column(sa.String(64), nullable=False, comment="角色编码（唯一，如 admin/project_admin）")
    role_name: Mapped[str] = mapped_column(sa.String(64), nullable=False, comment="角色名称")
    role_type: Mapped[str] = mapped_column(
        sa.String(16), nullable=False, default="business", server_default=sa.text("'business'"), comment="类型：builtin/business"
    )
    description: Mapped[str | None] = mapped_column(sa.String(255), nullable=True, comment="角色描述")
    create_time: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, default=utcnow, server_default=now_default(), comment="创建时间"
    )
    update_time: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, default=utcnow, onupdate=utcnow, server_default=now_default(), comment="更新时间"
    )
    is_delete: Mapped[int] = mapped_column(
        sa.SMALLINT(), nullable=False, default=0, server_default=sa.text("0"), comment="是否删除：0/1"
    )


# ------------------------------------------------------------
# platform.user_role：用户-角色绑定（一个用户可拥有多个角色）
# ------------------------------------------------------------
class UserRole(PlatformBase):
    """用户-角色绑定：逻辑删除（is_delete=1），重新授予时恢复原记录。"""

    __tablename__ = "user_role"
    __table_args__ = (
        sa.Index("uk_user_role", "user_id", "role_id", unique=True),
        sa.Index("idx_user_role_role", "role_id"),
        {"comment": "用户-角色绑定（一个用户多个角色）"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, sa.Identity(), primary_key=True, comment="自增主键")
    user_id: Mapped[str] = mapped_column(sa.String(32), nullable=False, comment="用户 id（user_xxxx）")
    role_id: Mapped[str] = mapped_column(sa.String(32), nullable=False, comment="角色 id（role_xxxx）")
    create_time: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, default=utcnow, server_default=now_default(), comment="授予时间"
    )
    update_time: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, default=utcnow, onupdate=utcnow, server_default=now_default(), comment="更新时间"
    )
    is_delete: Mapped[int] = mapped_column(
        sa.SMALLINT(), nullable=False, default=0, server_default=sa.text("0"), comment="是否删除：0/1"
    )


__all__ = [
    "App",
    "AppDatabaseAccount",
    "AppDataset",
    "AppMember",
    "PlatformBase",
    "Role",
    "User",
    "UserRole",
    "metadata",
]
