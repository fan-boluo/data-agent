"""业务角色独立成语义层表（biz_role / biz_user_role）。

真源：init/semantic_schema.sql（本节内容已同步，重装库与迁移结果一致）。

设计（2026-12-11 决策）：
  - 数据角色与平台功能角色分治：platform.role / user_role 只承载系统角色
    （user/admin/project_admin/biz_db_admin），JWT.role_codes 不再塞业务角色；
    行/列权限的业务角色全部来自 semantic.biz_role。
  - biz_role 按 datasource 隔离，唯一键 (datasource_id, role_code)，三套数据集
    可各建同名角色（如 sales_east），不再受 platform.role 全局唯一码约束。
  - biz_user_role 是用户↔业务角色绑定，user_id 为 platform.user.id 的逻辑引用
    （跨 schema 不建 FK，与 role_scope 同策略：用户身份仍归 platform，
     角色定义与绑定归 semantic）。
  - role_scope.subject_type='role' 时 subject_id 改存 biz_role.id（文本），
    角色改名不再导致范围静默失配；user/all 分支保持原语义。

约定沿用 0012：幂等（IF EXISTS），DDL 逐条 execute（asyncpg 不支持一次多条）。
"""

from __future__ import annotations

from alembic import op

# 版本标识：up=0014 / down=0013（0013 已被 metric_expression_jsonb 占用）
revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

_CREATE_BIZ_ROLE = """
CREATE TABLE IF NOT EXISTS semantic.biz_role (
  id            BIGSERIAL PRIMARY KEY,
  datasource_id BIGINT      NOT NULL REFERENCES semantic.meta_datasource(id) ON DELETE CASCADE,
  role_code     TEXT        NOT NULL,
  role_name     TEXT        NOT NULL,
  description   TEXT        NOT NULL DEFAULT '',
  enabled       BOOLEAN     NOT NULL DEFAULT TRUE,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (datasource_id, role_code)
)
"""

_CREATE_BIZ_USER_ROLE = """
CREATE TABLE IF NOT EXISTS semantic.biz_user_role (
  id            BIGSERIAL PRIMARY KEY,
  biz_role_id   BIGINT      NOT NULL REFERENCES semantic.biz_role(id) ON DELETE CASCADE,
  user_id       VARCHAR(32) NOT NULL,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (biz_role_id, user_id)
)
"""


def upgrade() -> None:
    op.execute(_CREATE_BIZ_ROLE)
    op.execute("COMMENT ON TABLE semantic.biz_role IS '业务角色：按数据源隔离，行/列权限的主体来源'")
    op.execute("COMMENT ON COLUMN semantic.biz_role.role_code IS '角色编码，同一数据源内唯一'")
    op.execute(_CREATE_BIZ_USER_ROLE)
    op.execute("COMMENT ON TABLE semantic.biz_user_role IS '用户↔业务角色绑定（user_id 为 platform.user.id 逻辑引用）'")
    op.execute("CREATE INDEX IF NOT EXISTS idx_biz_user_role_user ON semantic.biz_user_role (user_id)")
    op.execute(
        "COMMENT ON COLUMN semantic.role_scope.subject_id IS "
        "'主体标识：role=biz_role.id；user=platform.user.id；all 时为空'"
    )
    # 列权限策略尚无消费方，仅同步主体语义：role 主体同样指向 biz_role.id
    op.execute(
        "COMMENT ON COLUMN semantic.meta_column_policy.subject_id IS "
        "'主体标识：role=biz_role.id；user=platform.user.id；all 时为空'"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS semantic.biz_user_role")
    op.execute("DROP TABLE IF EXISTS semantic.biz_role")
    op.execute("COMMENT ON COLUMN semantic.role_scope.subject_id IS '角色编码或 user_id'")
    op.execute("COMMENT ON COLUMN semantic.meta_column_policy.subject_id IS NULL")
