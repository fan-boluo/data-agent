"""回填存量项目的数据库账号登记。

0005 只建表，不含历史数据。本迁移读取 platform.app 中已有 schema 的项目，
按 user_<app_id> 生成账号名，并使用 POSTGRES_PROJECT_PASSWORD 生成密文登记。
账号实体仍需运维在 PostgreSQL 实例中创建并授权。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from shared.config.config import get_settings
from shared.utils.secret import decrypt_secret, encrypt_secret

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

    plain_password = decrypt_secret(settings.postgres_project_password)
    if not plain_password:
        raise RuntimeError("POSTGRES_PROJECT_PASSWORD 不能为空，无法回填存量项目账号")
    password_cipher = encrypt_secret(plain_password)

    bind.execute(
        sa.text(
            "INSERT INTO platform.app_database_account "
            "(app_id, database_name, schema_name, account_name, password_cipher) "
            "VALUES (:app_id, :database_name, :schema_name, :account_name, :password_cipher) "
            "ON CONFLICT (app_id) DO NOTHING"
        ),
        [
            {
                "app_id": row["id"],
                "database_name": settings.postgres_project_db,
                "schema_name": row["db_name"],
                "account_name": f"{settings.postgres_project_user_prefix}{row['id']}",
                "password_cipher": password_cipher,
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
