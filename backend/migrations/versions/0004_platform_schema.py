"""平台账号与项目权限：新建 platform schema 的 4 张表。

真源：init/pg_platform_schema.sql。本迁移只做 DDL，数据迁移由
backend/scripts/migrate_platform_to_pg.py 单独执行（MySQL 三表 + 默认授权）。

约定：
  - user 是 SQL 关键字，表名写 "user"；
  - is_delete 保持 SMALLINT 的 0/1 语义，不转 boolean；
  - app_member.id 用 IDENTITY（迁移数据后 setval），app_dataset.id 用 BIGSERIAL。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

# 版本标识：up=0004 / down=0003
revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS platform")

    op.create_table(
        "user",
        sa.Column("id", sa.String(32), nullable=False, comment="id（user_xxxx，服务层生成）"),
        sa.Column("user_account", sa.String(256), nullable=False, comment="账号"),
        sa.Column("user_password", sa.String(512), nullable=False, comment="密码（MD5，算法不变）"),
        sa.Column("user_name", sa.String(256), nullable=True, comment="用户昵称"),
        sa.Column("user_profile", sa.String(512), nullable=True, comment="用户简介"),
        sa.Column("user_role", sa.String(256), server_default=sa.text("'user'"), nullable=False, comment="角色：user/admin"),
        sa.Column("edit_time", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False, comment="编辑时间"),
        sa.Column("create_time", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False, comment="创建时间"),
        sa.Column("update_time", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False, comment="更新时间"),
        sa.Column("is_delete", sa.SMALLINT(), server_default=sa.text("0"), nullable=False, comment="是否删除：0/1"),
        sa.PrimaryKeyConstraint("id"),
        schema="platform",
        comment="平台账号（原 MySQL user）",
    )
    op.create_index("uk_user_account", "user", ["user_account"], unique=True, schema="platform")
    op.create_index("idx_user_name", "user", ["user_name"], unique=False, schema="platform")

    op.create_table(
        "app",
        sa.Column("id", sa.String(32), nullable=False, comment="id（app_xxxx，服务层生成）"),
        sa.Column("app_name", sa.String(128), nullable=False, comment="项目名称"),
        sa.Column("db_name", sa.String(128), nullable=True, comment="项目自建 schema 名（analysis 库），非业务库"),
        sa.Column("owner", sa.String(32), nullable=False, comment="项目属主（user_xxxx）"),
        sa.Column("create_time", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False, comment="创建时间"),
        sa.Column("update_time", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False, comment="更新时间"),
        sa.Column("is_delete", sa.SMALLINT(), server_default=sa.text("0"), nullable=False, comment="是否删除：0/1"),
        sa.PrimaryKeyConstraint("id"),
        schema="platform",
        comment="项目（原 MySQL app）",
    )
    op.create_index("idx_app_name", "app", ["app_name"], unique=False, schema="platform")
    op.create_index("idx_app_owner", "app", ["owner"], unique=False, schema="platform")

    op.create_table(
        "app_member",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False, comment="自增主键"),
        sa.Column("app_id", sa.String(32), nullable=False, comment="项目 id（app_xxxx）"),
        sa.Column("user_id", sa.String(32), nullable=False, comment="成员用户 id（user_xxxx）"),
        sa.Column("create_time", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False, comment="创建时间"),
        sa.Column("update_time", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False, comment="更新时间"),
        sa.Column("is_delete", sa.SMALLINT(), server_default=sa.text("0"), nullable=False, comment="是否删除：0/1"),
        sa.PrimaryKeyConstraint("id"),
        schema="platform",
        comment="项目成员（只存普通成员，owner 由 app.owner 表达）",
    )
    op.create_index("uk_app_member_app_user", "app_member", ["app_id", "user_id"], unique=True, schema="platform")
    op.create_index("idx_app_member_user", "app_member", ["user_id"], unique=False, schema="platform")

    op.create_table(
        "app_dataset",
        # BigInteger 主键 + autoincrement → PG 编译为 BIGSERIAL
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False, comment="自增主键"),
        sa.Column("app_id", sa.String(32), nullable=False, comment="项目 id（app_xxxx）"),
        sa.Column("db_name", sa.String(64), nullable=False, comment="业务库 PG database 名"),
        sa.Column("schema_name", sa.String(64), nullable=False, comment="业务库下 schema"),
        sa.Column("granted_by", sa.String(32), server_default=sa.text("''"), nullable=False, comment="授权操作人 user id"),
        sa.Column("create_time", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False, comment="授权时间"),
        sa.PrimaryKeyConstraint("id"),
        schema="platform",
        comment="项目→业务库授权（与 PUBLIC_DATASETS 的 db+schema 对应）",
    )
    op.create_index("uk_app_dataset", "app_dataset", ["app_id", "db_name", "schema_name"], unique=True, schema="platform")


def downgrade() -> None:
    op.drop_index("uk_app_dataset", table_name="app_dataset", schema="platform")
    op.drop_table("app_dataset", schema="platform")
    op.drop_index("idx_app_member_user", table_name="app_member", schema="platform")
    op.drop_index("uk_app_member_app_user", table_name="app_member", schema="platform")
    op.drop_table("app_member", schema="platform")
    op.drop_index("idx_app_owner", table_name="app", schema="platform")
    op.drop_index("idx_app_name", table_name="app", schema="platform")
    op.drop_table("app", schema="platform")
    op.drop_index("idx_user_name", table_name="user", schema="platform")
    op.drop_index("uk_user_account", table_name="user", schema="platform")
    op.drop_table("user", schema="platform")
    op.execute("DROP SCHEMA IF EXISTS platform")
