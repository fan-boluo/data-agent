"""项目数据库账号登记：新增 platform.app_database_account。

真源：init/pg_platform_schema.sql。账号名规则 user_<app_id>，口令密文保存，
账号实体由运维在 PostgreSQL 实例中创建并赋予对应项目 schema 的 CRUD 权限。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

# 版本标识：up=0005 / down=0004
revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "app_database_account",
        sa.Column("app_id", sa.String(32), nullable=False, comment="项目 ID（app_xxxx）"),
        sa.Column(
            "database_name",
            sa.String(64),
            server_default=sa.text("'analysis'"),
            nullable=False,
            comment="项目库 PG database 名",
        ),
        sa.Column("schema_name", sa.String(128), nullable=False, comment="项目 schema 名"),
        sa.Column("account_name", sa.String(63), nullable=False, comment="数据库账号（user_<app_id>）"),
        sa.Column("password_cipher", sa.Text(), nullable=False, comment="口令密文（enc:...）"),
        sa.Column(
            "create_time",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
            comment="创建时间",
        ),
        sa.Column(
            "update_time",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
            comment="更新时间",
        ),
        sa.PrimaryKeyConstraint("app_id"),
        schema="platform",
        comment="项目数据库账号登记（口令密文，账号由运维创建）",
    )
    op.create_index(
        "uk_app_database_account_name",
        "app_database_account",
        ["account_name"],
        unique=True,
        schema="platform",
    )


def downgrade() -> None:
    op.drop_index("uk_app_database_account_name", table_name="app_database_account", schema="platform")
    op.drop_table("app_database_account", schema="platform")
