"""把已执行过的 0009 旧结构对齐到最终结构。

背景：开发库已经执行过旧版 0009（role.id 为 role_xxxx 字符串、role_type 为
builtin/business、platform."user".user_role 列仍在），而 0009 已被重写，
重写后的内容不会再跑。本迁移负责把存量库原地转换到最终口径：

  - platform.role.id：VARCHAR(32) -> BIGINT 自增（内置角色固定 1~4）
  - platform.user_role.role_id：VARCHAR(32) -> BIGINT
  - platform.role.role_type：builtin/business -> 系统/业务
  - platform."user".user_role：先回填 admin 绑定到 user_role 表，再删列
  - 存量 user / project_admin 绑定补齐（幂等）

业务角色和已授予的角色绑定会暂存后原样恢复，不丢数据；检测到已是新结构则直接跳过。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

# 版本标识：up=0010 / down=0009
revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

_BUILTIN_ROLES = (
    (1, "user", "普通用户", "注册默认角色"),
    (2, "admin", "管理员", "平台管理员"),
    (3, "project_admin", "项目管理员", "项目创建人自动获得，全局角色"),
    (4, "biz_db_admin", "业务库管理员", "可管理角色及角色成员"),
)
_BUILTIN_CODES = ("user", "admin", "project_admin", "biz_db_admin")


def _table_names(insp: sa.Inspector) -> set[str]:
    return set(insp.get_table_names(schema="platform"))


def _column_names(insp: sa.Inspector, table: str) -> set[str]:
    return {col["name"] for col in insp.get_columns(table, schema="platform")}


def _id_is_bigint(insp: sa.Inspector, table: str) -> bool:
    for col in insp.get_columns(table, schema="platform"):
        if col["name"] == "id":
            return isinstance(col["type"], sa.BigInteger)
    return False


def _create_role_table() -> None:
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
            "create_time", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "update_time", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("is_delete", sa.SMALLINT(), server_default=sa.text("0"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        schema="platform",
        comment="角色定义（系统角色 + 业务角色）",
    )
    op.create_index("uk_role_code", "role", ["role_code"], unique=True, schema="platform")


def _create_user_role_table() -> None:
    op.create_table(
        "user_role",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False, comment="自增主键"),
        sa.Column("user_id", sa.String(32), nullable=False, comment="用户 id（user_xxxx）"),
        sa.Column("role_id", sa.BigInteger(), nullable=False, comment="角色 id（platform.role.id）"),
        sa.Column(
            "create_time", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "update_time", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("is_delete", sa.SMALLINT(), server_default=sa.text("0"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        schema="platform",
        comment="用户-角色绑定（一个用户多个角色）",
    )
    op.create_index("uk_user_role", "user_role", ["user_id", "role_id"], unique=True, schema="platform")
    op.create_index("idx_user_role_role", "user_role", ["role_id"], unique=False, schema="platform")


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    names = _table_names(insp)
    if "role" not in names or "user_role" not in names:
        return
    user_has_role_col = "user_role" in _column_names(insp, "user")
    # 已是最终结构（例如库被重建后直接跑过新版 0009）：无需变更
    if not user_has_role_col and _id_is_bigint(insp, "role"):
        return

    # 1) 删列前先把旧 user.user_role='admin' 回填为 admin 角色绑定
    if user_has_role_col:
        op.execute(
            sa.text(
                "INSERT INTO platform.user_role (user_id, role_id) "
                "SELECT u.id, r.id FROM platform.\"user\" u "
                "JOIN platform.role r ON r.role_code = 'admin' "
                "WHERE u.is_delete = 0 AND u.user_role = 'admin' "
                "AND NOT EXISTS (SELECT 1 FROM platform.user_role ur "
                "  WHERE ur.user_id = u.id AND ur.role_id = r.id)"
            )
        )

    # 2) 暂存角色定义与有效绑定（role_code 作为跨结构的稳定键）
    op.execute(sa.text("DROP TABLE IF EXISTS pg_temp._m0010_role"))
    op.execute(sa.text("DROP TABLE IF EXISTS pg_temp._m0010_binding"))
    op.execute(
        sa.text(
            "CREATE TEMP TABLE _m0010_role AS "
            "SELECT role_code, role_name, "
            "  CASE WHEN role_type = 'builtin' THEN '系统' ELSE '业务' END AS role_type, "
            "  description, create_time, update_time, is_delete FROM platform.role"
        )
    )
    op.execute(
        sa.text(
            "CREATE TEMP TABLE _m0010_binding AS "
            "SELECT DISTINCT ur.user_id, r.role_code, ur.create_time, ur.update_time "
            "FROM platform.user_role ur "
            "JOIN platform.role r ON r.id::text = ur.role_id::text "
            "WHERE ur.is_delete = 0"
        )
    )

    # 3) 按最终结构重建两张表（索引随 DROP TABLE 一并移除）
    op.drop_table("user_role", schema="platform")
    op.drop_table("role", schema="platform")
    _create_role_table()
    _create_user_role_table()

    # 4) 内置角色固定 id 1~4，业务角色从 5 开始顺序恢复
    for role_id, role_code, role_name, description in _BUILTIN_ROLES:
        op.execute(
            sa.text(
                "INSERT INTO platform.role (id, role_code, role_name, role_type, description) "
                "VALUES (:id, :code, :name, '系统', :description) "
                "ON CONFLICT (role_code) DO NOTHING"
            ).bindparams(id=role_id, code=role_code, name=role_name, description=description)
        )
    op.execute(
        sa.text(
            "INSERT INTO platform.role "
            "(id, role_code, role_name, role_type, description, create_time, update_time, is_delete) "
            "SELECT (row_number() OVER (ORDER BY role_code) + 4)::bigint, role_code, role_name, "
            "  '业务', description, create_time, update_time, is_delete "
            "FROM _m0010_role "
            "WHERE role_code NOT IN ('user', 'admin', 'project_admin', 'biz_db_admin') "
            "AND NOT EXISTS (SELECT 1 FROM platform.role r WHERE r.role_code = _m0010_role.role_code)"
        )
    )
    op.execute(
        sa.text(
            "SELECT setval(pg_get_serial_sequence('platform.role', 'id'), "
            "GREATEST((SELECT COALESCE(MAX(id), 4) FROM platform.role), 4), true)"
        )
    )

    # 5) 恢复用户-角色绑定
    op.execute(
        sa.text(
            "INSERT INTO platform.user_role (user_id, role_id, create_time, update_time) "
            "SELECT l.user_id, r.id, l.create_time, l.update_time "
            "FROM _m0010_binding l JOIN platform.role r ON r.role_code = l.role_code "
            "WHERE NOT EXISTS (SELECT 1 FROM platform.user_role ur "
            "  WHERE ur.user_id = l.user_id AND ur.role_id = r.id)"
        )
    )

    # 6) 补齐 user / project_admin 绑定，再删除旧列
    for role_id in (1, 3):
        op.execute(
            sa.text(
                "INSERT INTO platform.user_role (user_id, role_id) "
                "SELECT u.id, :role_id FROM platform.\"user\" u "
                "WHERE u.is_delete = 0 "
                "AND NOT EXISTS (SELECT 1 FROM platform.user_role ur "
                "  WHERE ur.user_id = u.id AND ur.role_id = :role_id)"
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
    if user_has_role_col:
        op.drop_column("user", "user_role", schema="platform")

    op.execute(sa.text("DROP TABLE IF EXISTS pg_temp._m0010_binding"))
    op.execute(sa.text("DROP TABLE IF EXISTS pg_temp._m0010_role"))


def downgrade() -> None:
    """回滚到 0009 旧结构：字符串角色 id、builtin/business、user.user_role 列。"""
    insp = sa.inspect(op.get_bind())
    if "role" not in _table_names(insp) or not _id_is_bigint(insp, "role"):
        return

    op.execute(sa.text("DROP TABLE IF EXISTS pg_temp._m0010_role"))
    op.execute(sa.text("DROP TABLE IF EXISTS pg_temp._m0010_binding"))
    op.execute(
        sa.text(
            "CREATE TEMP TABLE _m0010_role AS "
            "SELECT role_code, role_name, "
            "  CASE WHEN role_type = '系统' THEN 'builtin' ELSE 'business' END AS role_type, "
            "  description, create_time, update_time, is_delete FROM platform.role"
        )
    )
    op.execute(
        sa.text(
            "CREATE TEMP TABLE _m0010_binding AS "
            "SELECT DISTINCT ur.user_id, r.role_code "
            "FROM platform.user_role ur JOIN platform.role r ON r.id = ur.role_id "
            "WHERE ur.is_delete = 0"
        )
    )

    if "user_role" not in _column_names(insp, "user"):
        op.add_column(
            "user",
            sa.Column(
                "user_role", sa.String(256), server_default=sa.text("'user'"), nullable=False, comment="角色：user/admin"
            ),
            schema="platform",
        )
        op.execute(
            sa.text(
                "UPDATE platform.\"user\" u SET user_role = 'admin' "
                "WHERE EXISTS (SELECT 1 FROM _m0010_binding l "
                "  WHERE l.user_id = u.id AND l.role_code = 'admin')"
            )
        )

    op.drop_table("user_role", schema="platform")
    op.drop_table("role", schema="platform")
    op.create_table(
        "role",
        sa.Column("id", sa.String(32), nullable=False, comment="id（role_xxxx）"),
        sa.Column("role_code", sa.String(64), nullable=False),
        sa.Column("role_name", sa.String(64), nullable=False),
        sa.Column("role_type", sa.String(16), server_default=sa.text("'business'"), nullable=False),
        sa.Column("description", sa.String(255), nullable=True),
        sa.Column("create_time", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("update_time", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("is_delete", sa.SMALLINT(), server_default=sa.text("0"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        schema="platform",
    )
    op.create_index("uk_role_code", "role", ["role_code"], unique=True, schema="platform")
    for _, role_code, role_name, description in _BUILTIN_ROLES:
        op.execute(
            sa.text(
                "INSERT INTO platform.role (id, role_code, role_name, role_type, description) "
                "SELECT :id, :code, :name, 'builtin', :description "
                "WHERE NOT EXISTS (SELECT 1 FROM platform.role WHERE role_code = :code)"
            ).bindparams(id=f"role_{role_code}", code=role_code, name=role_name, description=description)
        )
    op.execute(
        sa.text(
            "INSERT INTO platform.role (id, role_code, role_name, role_type, description, create_time, update_time, is_delete) "
            "SELECT 'role_' || role_code, role_code, role_name, 'business', description, "
            "  create_time, update_time, is_delete FROM _m0010_role "
            "WHERE role_code NOT IN ('user', 'admin', 'project_admin', 'biz_db_admin') "
            "AND NOT EXISTS (SELECT 1 FROM platform.role r WHERE r.role_code = _m0010_role.role_code)"
        )
    )
    op.create_table(
        "user_role",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("user_id", sa.String(32), nullable=False),
        sa.Column("role_id", sa.String(32), nullable=False),
        sa.Column("create_time", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("update_time", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("is_delete", sa.SMALLINT(), server_default=sa.text("0"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        schema="platform",
    )
    op.create_index("uk_user_role", "user_role", ["user_id", "role_id"], unique=True, schema="platform")
    op.create_index("idx_user_role_role", "user_role", ["role_id"], unique=False, schema="platform")
    op.execute(
        sa.text(
            "INSERT INTO platform.user_role (user_id, role_id) "
            "SELECT l.user_id, r.id FROM _m0010_binding l "
            "JOIN platform.role r ON r.role_code = l.role_code "
            "WHERE NOT EXISTS (SELECT 1 FROM platform.user_role ur "
            "  WHERE ur.user_id = l.user_id AND ur.role_id = r.id)"
        )
    )
    op.execute(sa.text("DROP TABLE IF EXISTS pg_temp._m0010_binding"))
    op.execute(sa.text("DROP TABLE IF EXISTS pg_temp._m0010_role"))
