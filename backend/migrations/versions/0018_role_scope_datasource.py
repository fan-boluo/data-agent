"""B3：role_scope 加 datasource_id，闭合 user/all 主体跨数据集串味。

背景（2026-12-12）：
  role 主体因 biz_role.id 全局唯一而天然隔离；但 subject_type=user/all 的范围
  原来没有数据集归属，同名 scope_dim（如 branch_id）会在三套数据集间共用，
  A 数据集的范围可能被 B 数据集的策略命中。加 datasource_id 作为归属标签：
  0 = 全局（存量兼容），非 0 = 仅该数据集生效。

唯一键保持 (subject_type, subject_id, scope_dim) 不变：role 主体本就按
biz_role.id 隔离，user/all 主体同一维度只应有一份范围，避免改键破坏存量。

真源：init/semantic_schema.sql（已同步）；幂等 DDL，逐条 execute。
"""

from __future__ import annotations

from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None

_ADD_COLUMN = """
ALTER TABLE IF EXISTS semantic.role_scope
  ADD COLUMN IF NOT EXISTS datasource_id BIGINT NOT NULL DEFAULT 0
"""

_BACKFILL_ROLE = """
UPDATE semantic.role_scope rs
   SET datasource_id = r.datasource_id
  FROM semantic.biz_role r
 WHERE rs.subject_type = 'role'
   AND rs.subject_id = r.id::text
   AND rs.datasource_id = 0
"""

_COMMENT = """
COMMENT ON COLUMN semantic.role_scope.datasource_id IS
  '归属数据集 meta_datasource.id；0=全局（存量兼容），非 0 仅该数据集生效'
"""

_INDEX = """
CREATE INDEX IF NOT EXISTS idx_role_scope_datasource
  ON semantic.role_scope (datasource_id, scope_dim)
"""


def upgrade() -> None:
    op.execute(_ADD_COLUMN)
    op.execute(_BACKFILL_ROLE)
    op.execute(_COMMENT)
    op.execute(_INDEX)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS semantic.idx_role_scope_datasource")
    op.execute("ALTER TABLE IF EXISTS semantic.role_scope DROP COLUMN IF EXISTS datasource_id")
