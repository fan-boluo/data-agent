"""用户多角色：角色定义表 + 用户-角色绑定表 + 内置角色种子。

真源：init/pg_platform_schema.sql。角色唯一来源为 platform.user_role 绑定表，
user/user_role 列已移除；JWT 与前端守卫按用户角色编码派生，管理员行为不变。

约定：
  - 幂等：建表前先判断存在，避免与 init 脚本重复执行冲突；
  - 内置角色用固定 id（1~4）方便识别与回填；
  - 存量回填：所有账号授予 user 角色、admin 账号授予 admin 角色、项目创建人授予 project_admin。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

# 版本标识：up=0009 / down=0008
revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

_BUILTIN_ROLES = (
    (1, "user", "普通用户", "系统", "注册默认角色"),
    (2, "admin", "管理员", "系统", "平台管理员"),
    (3, "project_admin", "项目管理员", "系统", "项目创建人自动获得，全局角色"),
    (4, "biz_db_admin", "业务库管理员", "系统", "可管理角色及角色成员"),
)


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing = set(inspector.get_table_names(schema="platform"))

    if "role" not in existing:
        op.create_table(
            "role",
            sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False, comment="自增主键"),
            sa.Column("role_code", sa.String(64), nullable=False, comment="角色编码（唯一）"),
            sa.Column("role_name", sa.String(64), nullable=False, comment="角色名称"),
            sa.Column(
                "role_type",
                sa.String(16),
                server_default=sa.text("'系统'"),
                nullable=False,
                comment="类型：系统/业务",
            ),
            sa.Column("description", sa.String(255), nullable=True, comment="角色描述"),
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
            sa.Column("is_delete", sa.SMALLINT(), server_default=sa.text("0"), nullable=False, comment="是否删除：0/1"),
            sa.PrimaryKeyConstraint("id"),
            schema="platform",
            comment="角色定义（系统角色 + 业务角色）",
        )
    op.create_index("uk_role_code", "role", ["role_code"], unique=True, schema="platform")

    if "user_role" not in existing:
        op.create_table(
            "user_role",
            sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False, comment="自增主键"),
            sa.Column("user_id", sa.String(32), nullable=False, comment="用户 id（user_xxxx）"),
            sa.Column("role_id", sa.BigInteger(), nullable=False, comment="角色 id（platform.role.id）"),
            sa.Column(
                "create_time",
                sa.TIMESTAMP(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
                comment="授予时间",
            ),
            sa.Column(
                "update_time",
                sa.TIMESTAMP(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
                comment="更新时间",
            ),
            sa.Column("is_delete", sa.SMALLINT(), server_default=sa.text("0"), nullable=False, comment="是否删除：0/1"),
            sa.PrimaryKeyConstraint("id"),
            schema="platform",
            comment="用户-角色绑定（一个用户多个角色）",
        )
    op.create_index("uk_user_role", "user_role", ["user_id", "role_id"], unique=True, schema="platform")
    op.create_index("idx_user_role_role", "user_role", ["role_id"], unique=False, schema="platform")

    for role_id, role_code, role_name, role_type, description in _BUILTIN_ROLES:
        op.execute(
            sa.text(
                "INSERT INTO platform.role (id, role_code, role_name, role_type, description) "
                "SELECT :id, :code, :name, :type, :description "
                "WHERE NOT EXISTS (SELECT 1 FROM platform.role WHERE role_code = :code)"
            ).bindparams(
                id=role_id,
                code=role_code,
                name=role_name,
                type=role_type,
                description=description,
            )
        )

    # 身份序列推进到内置角色之后，避免后续新增角色撞固定 id
    op.execute(
        sa.text(
            "SELECT setval(pg_get_serial_sequence('platform.role', 'id'), "
            "GREATEST((SELECT MAX(id) FROM platform.role), 1), true)"
        )
    )

    # 存量账号：先按旧列授予 admin，再删除 user.user_role 列
    user_columns = {col["name"] for col in inspector.get_columns("user", schema="platform")}
    if "user_role" in user_columns:
        op.execute(
            sa.text(
                "INSERT INTO platform.user_role (user_id, role_id) "
                "SELECT a.id, 2 FROM platform.\"user\" a "
                "WHERE a.is_delete = 0 AND a.user_role = 'admin' "
                "AND NOT EXISTS (SELECT 1 FROM platform.user_role ur "
                "  WHERE ur.user_id = a.id AND ur.role_id = 2)"
            )
        )
        op.drop_column("user", "user_role", schema="platform")

    # 存量账号统一授予 user 角色；存量项目创建人授予 project_admin（幂等）
    for role_id in (1, 3):
        op.execute(
            sa.text(
                "INSERT INTO platform.user_role (user_id, role_id) "
                "SELECT a.id, :role_id FROM platform.\"user\" a "
                "WHERE a.is_delete = 0 "
                "AND NOT EXISTS (SELECT 1 FROM platform.user_role ur "
                "  WHERE ur.user_id = a.id AND ur.role_id = :role_id)"
            ).bindparams(role_id=role_id)
        )
    op.execute(
        sa.text(
            "INSERT INTO platform.user_role (user_id, role_id) "
            "SELECT DISTINCT a.owner, 3 FROM platform.app a "
            "WHERE a.is_delete = 0 "
            "AND NOT EXISTS (SELECT 1 FROM platform.user_role ur "
            "  WHERE ur.user_id = a.owner AND ur.role_id = 3)"
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM platform.user_role"))
    op.execute(sa.text("DELETE FROM platform.role"))
    op.add_column(
        "user",
        sa.Column("user_role", sa.String(256), server_default=sa.text("'user'"), nullable=False, comment="角色：user/admin"),
        schema="platform",
    )
    op.drop_index("idx_user_role_role", table_name="user_role", schema="platform")
    op.drop_index("uk_user_role", table_name="user_role", schema="platform")
    op.drop_table("user_role", schema="platform")
    op.drop_index("uk_role_code", table_name="role", schema="platform")
    op.drop_table("role", schema="platform")
