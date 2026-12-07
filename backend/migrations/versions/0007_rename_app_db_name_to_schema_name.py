"""项目 schema 语义更名：platform.app.db_name → schema_name。

项目自建库已统一为 PG schema，字段语义是 schema 名而非 database 名，
与 app_database_account.schema_name / app_dataset.schema_name 对齐。

真源：init/pg_platform_schema.sql。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

# 版本标识：up=0007 / down=0006
revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 列重命名：索引/约束引用列名时会自动跟随（PG RENAME 语义）
    op.alter_column(
        "app",
        "db_name",
        new_column_name="schema_name",
        schema="platform",
        existing_type=sa.String(128),
        existing_nullable=True,
        comment="项目自建 schema 名（analysis 库），非业务库",
    )


def downgrade() -> None:
    op.alter_column(
        "app",
        "schema_name",
        new_column_name="db_name",
        schema="platform",
        existing_type=sa.String(128),
        existing_nullable=True,
        comment="项目自建 schema 名（analysis 库），非业务库",
    )
