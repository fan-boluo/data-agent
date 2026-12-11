"""A4：业务角色加 schema_name 归属，支持「仓库+模式」两级过滤展示。

真源：init/semantic_schema.sql（本节内容已同步，重装库与迁移结果一致）。

背景（2026-12-11）：
  biz_role 原按 datasource 隔离（唯一键 datasource_id+role_code），但一个
  datasource 下可有多个 schema（库/模式两级），权限配置页选中模式后无法只
  展示该模式的业务角色。加 schema_name 作为归属标签（空串=不限模式，兼容
  存量数据），list_biz_roles 按 datasource+schema 过滤。

  唯一键保持不变：schema_name 只是归属/过滤标签，不参与权限解析主体定位。
  role_scope.subject_id 仍指向 biz_role.id，不受影响。

约定沿用 0014：幂等（IF NOT EXISTS），DDL 逐条 execute（asyncpg 不支持多条）。
"""

from __future__ import annotations

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

_ADD_SCHEMA_NAME = """
ALTER TABLE IF EXISTS semantic.biz_role
  ADD COLUMN IF NOT EXISTS schema_name TEXT NOT NULL DEFAULT ''
"""

_COMMENT = """
COMMENT ON COLUMN semantic.biz_role.schema_name IS
  '归属模式名；空串表示不限模式（存量兼容），用于权限配置页按模式过滤'
"""


def upgrade() -> None:
    op.execute(_ADD_SCHEMA_NAME)
    op.execute(_COMMENT)


def downgrade() -> None:
    op.execute("ALTER TABLE IF EXISTS semantic.biz_role DROP COLUMN IF EXISTS schema_name")
