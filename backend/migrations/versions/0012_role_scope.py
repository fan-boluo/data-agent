"""角色数据范围绑定（role_scope）+ 行权限策略解耦。

真源：init/semantic_schema.sql（本节内容已同步，重装库与迁移结果一致）。

设计（docs/语义层设计.md §4 + 2026-12-11 A1 决策）：
  - 权限值以「主体 × 维度」为单位抽成 semantic.role_scope 一份，多表共用。
    例：角色 car_sales_east 在 branch_id 维度看到门店 [1,2,3]，无论
    sales_order / vehicle_stock / customer_info 都复用这一份值集合。
  - meta_row_policy 退化为「表 × 维度」声明：这张表用哪个物理字段承载
    该维度（sales_order.sales_branch_id / vehicle_stock.branch_id）、是否必须
    注入权限节点（required，fail-closed 依据）。主体绑定下沉到 role_scope，
    故删除旧的 subject_type / subject_id / scope_rule 三列。
  - 角色编码直接存文本，不建 platform.role 跨 schema FK（角色可动态创建/注销，
    语义层只按编码匹配，避免删除角色时的级联副作用）。

约定沿用 0008：幂等（IF EXISTS），DDL 逐条 execute（asyncpg 不支持一次多条）。
meta_row_policy 尚无读写方（无 CRUD/API），直接重建，不存在数据迁移。
"""

from __future__ import annotations

from alembic import op

# 版本标识：up=0012 / down=0011
revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

_CREATE_ROLE_SCOPE = """
CREATE TABLE IF NOT EXISTS semantic.role_scope (
  id            BIGSERIAL PRIMARY KEY,
  subject_type  TEXT        NOT NULL DEFAULT 'role'
                CHECK (subject_type IN ('role', 'user', 'all')),
  subject_id    TEXT        NOT NULL DEFAULT '',
  scope_dim     TEXT        NOT NULL,
  scope_type    TEXT        NOT NULL DEFAULT 'dept'
                CHECK (scope_type IN ('dept', 'self', 'custom')),
  scope_values  JSONB       NOT NULL DEFAULT '[]'::jsonb,
  enabled       BOOLEAN     NOT NULL DEFAULT TRUE,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (subject_type, subject_id, scope_dim)
)
"""

_CREATE_ROW_POLICY = """
CREATE TABLE semantic.meta_row_policy (
  id            BIGSERIAL PRIMARY KEY,
  datasource_id BIGINT      NOT NULL REFERENCES semantic.meta_datasource(id) ON DELETE CASCADE,
  schema_name   TEXT        NOT NULL DEFAULT '',
  table_name    TEXT        NOT NULL,
  scope_dim     TEXT        NOT NULL,
  scope_field   TEXT        NOT NULL,
  scope_type    TEXT        NOT NULL DEFAULT 'dept'
                CHECK (scope_type IN ('dept', 'self', 'custom')),
  required      BOOLEAN     NOT NULL DEFAULT TRUE,
  enabled       BOOLEAN     NOT NULL DEFAULT TRUE,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (datasource_id, schema_name, table_name, scope_dim)
)
"""

_ROW_POLICY_OLD = """
CREATE TABLE semantic.meta_row_policy (
  id            BIGSERIAL PRIMARY KEY,
  datasource_id BIGINT      NOT NULL REFERENCES semantic.meta_datasource(id) ON DELETE CASCADE,
  schema_name   TEXT        NOT NULL DEFAULT '',
  table_name    TEXT        NOT NULL,
  scope_type    TEXT        NOT NULL CHECK (scope_type IN ('dept', 'self', 'custom')),
  scope_field   TEXT        NOT NULL,
  scope_rule    JSONB       NOT NULL DEFAULT '{}'::jsonb,
  subject_type  TEXT        NOT NULL DEFAULT 'role' CHECK (subject_type IN ('role', 'user', 'all')),
  subject_id    TEXT        NOT NULL DEFAULT '',
  enabled       BOOLEAN     NOT NULL DEFAULT TRUE,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (datasource_id, schema_name, table_name, subject_type, subject_id, scope_type)
)
"""


def upgrade() -> None:
    op.execute(_CREATE_ROLE_SCOPE)
    op.execute("COMMENT ON TABLE semantic.role_scope IS '角色/用户数据范围：主体×维度→值集合，多表共用'")
    op.execute(
        "COMMENT ON COLUMN semantic.role_scope.scope_dim IS "
        "'权限维度逻辑名（如 branch_id），meta_row_policy 按此引用；同维度值只存一份'"
    )
    op.execute(
        "COMMENT ON COLUMN semantic.role_scope.scope_values IS '白名单值数组（dept）；self 时为空，运行期取 user_id'"
    )
    op.execute("CREATE INDEX IF NOT EXISTS idx_role_scope_subject ON semantic.role_scope (subject_type, subject_id)")
    # meta_row_policy 无读写方，重建为新结构（主体绑定已下沉 role_scope）
    op.execute("DROP TABLE IF EXISTS semantic.meta_row_policy")
    op.execute(_CREATE_ROW_POLICY)
    op.execute("COMMENT ON TABLE semantic.meta_row_policy IS '行权限策略：表×维度声明（物理字段+是否必须注入）'")
    op.execute("COMMENT ON COLUMN semantic.meta_row_policy.scope_dim IS '权限维度逻辑名，关联 role_scope.scope_dim'")
    op.execute(
        "COMMENT ON COLUMN semantic.meta_row_policy.scope_field IS "
        "'本表物理冗余字段（如 sales_branch_id），注册期强校验'"
    )
    op.execute(
        "COMMENT ON COLUMN semantic.meta_row_policy.required IS 'true=该表必须有行权限节点，无范围命中即 fail-closed'"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_meta_row_policy_tbl "
        "ON semantic.meta_row_policy (datasource_id, schema_name, table_name)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS semantic.meta_row_policy")
    op.execute(_ROW_POLICY_OLD)
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_meta_row_policy_tbl "
        "ON semantic.meta_row_policy (datasource_id, schema_name, table_name)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_meta_row_policy_subject ON semantic.meta_row_policy (subject_type, subject_id)"
    )
    op.execute("DROP TABLE IF EXISTS semantic.role_scope")
