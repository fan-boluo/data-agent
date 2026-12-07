"""回填存量项目的数据库账号登记。

0005 只建表，不含历史数据。本迁移读取 platform.app 中已有 schema 的项目，
按 user_<app_id> 生成账号名并登记 database/schema/账号；password_cipher 留空，
待运维创建好 PostgreSQL 账号后，把该账号真实口令写入登记记录。
账号实体仍需运维在 PostgreSQL 实例中创建并授权。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from shared.config.config import get_settings

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    settings = get_settings()
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, db_name FROM platform.app "
            "WHERE db_name IS NOT NULL AND btrim(db_name) <> ''"
        )
    ).mappings().all()
    if not rows:
        return

    bind.execute(
        sa.text(
            "INSERT INTO platform.app_database_account "
            "(app_id, database_name, schema_name, account_name, password_cipher) "
            "VALUES (:app_id, :database_name, :schema_name, :account_name, '') "
            "ON CONFLICT (app_id) DO NOTHING"
        ),
        [
            {
                "app_id": row["id"],
                "database_name": settings.postgres_project_db,
                "schema_name": row["db_name"],
                "account_name": f"{settings.postgres_project_user_prefix}{row['id']}",
            }
            for row in rows
        ],
    )


def downgrade() -> None:
    settings = get_settings()
    op.execute(
        sa.text(
            "DELETE FROM platform.app_database_account a "
            "USING platform.app p "
            "WHERE a.app_id = p.id "
            "AND a.account_name = :account_prefix || p.id "
            "AND a.schema_name = p.db_name"
        ).bindparams(account_prefix=settings.postgres_project_user_prefix)
    )
