"""A2：补齐列卡字段迁移 + 列权限策略改用 column_id 外键。

真源：init/semantic_schema.sql（本节内容已同步，重装库与迁移结果一致）。

背景（2026-12-11 A2 核对）：
  1. meta_column.role/default_agg/value_domain 只在 init SQL 的幂等补列段存在，
     alembic 链从未同步——纯迁移建库会缺列，ORM/catalog/gates 全崩；
  2. meta_column.role 在 DDL/ORM 都无 CHECK 约束（注释声称有），可写入任意值；
  3. meta_column_policy 用 (datasource_id, schema_name, table_name, column_name)
     字符串四元组定位列，与 meta_column 的 table_id 外键形成两套坐标，无引用
     完整性，改表名/列名后静默失配。改为 column_id 外键，datasource_id 保留
     仅供列表过滤（与 meta_column join 一致）。

约定：幂等（IF EXISTS / pg_constraint 判存）；DDL 逐条 execute（asyncpg 不支持多语句）。
既有列权限策略表当前为空（零消费方、无写入 API），故直接重建，无数据迁移。
"""

from __future__ import annotations

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

_ADD_COLUMN_FIELDS = """
ALTER TABLE IF EXISTS semantic.meta_column
  ADD COLUMN IF NOT EXISTS role TEXT NOT NULL DEFAULT 'unknown',
  ADD COLUMN IF NOT EXISTS default_agg TEXT,
  ADD COLUMN IF NOT EXISTS value_domain JSONB
"""

_ADD_ROLE_CHECK = """
DO $do$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'meta_column_role_check'
  ) THEN
    ALTER TABLE semantic.meta_column
      ADD CONSTRAINT meta_column_role_check
      CHECK (role IN ('dimension', 'measure', 'time', 'key', 'unknown'));
  END IF;
END
$do$
"""

_CREATE_COLUMN_POLICY = """
CREATE TABLE IF NOT EXISTS semantic.meta_column_policy (
  id            BIGSERIAL PRIMARY KEY,
  column_id     BIGINT      NOT NULL REFERENCES semantic.meta_column(id) ON DELETE CASCADE,
  policy_type   TEXT        NOT NULL
                CHECK (policy_type IN ('hidden', 'masked')),
  mask_rule     TEXT        NOT NULL DEFAULT ''
                CHECK (mask_rule IN ('', 'hash', 'truncate', 'null')),
  subject_type  TEXT        NOT NULL DEFAULT 'role'
                CHECK (subject_type IN ('role', 'user', 'all')),
  subject_id    TEXT        NOT NULL DEFAULT '',
  enabled       BOOLEAN     NOT NULL DEFAULT TRUE,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (column_id, subject_type, subject_id)
)
"""


def upgrade() -> None:
    op.execute(_ADD_COLUMN_FIELDS)
    op.execute(_ADD_ROLE_CHECK)
    op.execute(
        "COMMENT ON COLUMN semantic.meta_column.role IS '列语义角色（非权限角色）：dimension/measure/time/key/unknown'"
    )
    # 当前列权限策略表为空且无写入方：直接重建，消除字符串四元组坐标
    op.execute("DROP TABLE IF EXISTS semantic.meta_column_policy")
    op.execute(_CREATE_COLUMN_POLICY)
    op.execute(
        "COMMENT ON TABLE semantic.meta_column_policy IS "
        "'列权限策略：hidden 不进 Scan 与模型上下文；masked 按规则脱敏后返回'"
    )
    op.execute(
        "COMMENT ON COLUMN semantic.meta_column_policy.subject_id IS "
        "'主体标识：role=biz_role.id；user=platform.user.id；all 时为空'"
    )
    op.execute("CREATE INDEX IF NOT EXISTS idx_meta_column_policy_col ON semantic.meta_column_policy (column_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS semantic.meta_column_policy")
    op.execute(
        """
        CREATE TABLE semantic.meta_column_policy (
          id            BIGSERIAL PRIMARY KEY,
          datasource_id BIGINT      NOT NULL REFERENCES semantic.meta_datasource(id) ON DELETE CASCADE,
          schema_name   TEXT        NOT NULL DEFAULT '',
          table_name    TEXT        NOT NULL,
          column_name   TEXT        NOT NULL,
          policy_type   TEXT        NOT NULL
                        CHECK (policy_type IN ('hidden', 'masked')),
          mask_rule     TEXT        NOT NULL DEFAULT ''
                        CHECK (mask_rule IN ('', 'hash', 'truncate', 'null')),
          subject_type  TEXT        NOT NULL DEFAULT 'role'
                        CHECK (subject_type IN ('role', 'user', 'all')),
          subject_id    TEXT        NOT NULL DEFAULT '',
          enabled       BOOLEAN     NOT NULL DEFAULT TRUE,
          created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
          updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
          UNIQUE (datasource_id, schema_name, table_name, column_name, subject_type, subject_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_meta_column_policy_tbl "
        "ON semantic.meta_column_policy (datasource_id, schema_name, table_name)"
    )
    op.execute("ALTER TABLE semantic.meta_column DROP CONSTRAINT IF EXISTS meta_column_role_check")
