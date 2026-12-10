"""语义层指标卡语义扩展 + 行列权限策略表。

真源：init/semantic_schema.sql（本节内容已同步，重装库与迁移结果一致）。

背景：指标卡新增指标族/判别/易混/公式/可加性/来源表/单位/生效日/语义绑定等列，
支撑《指标查询服务设计.md》的契约编译与近似指标消歧；新增行/列权限策略两表，
由编译期强制注入（fail-closed），策略登记（语义层）与策略执行（指标查询）分层。

约定：
  1. 只增不删：新列全部带默认值，旧代码（裸 SQL 读写）不受影响；
  2. 幂等：semantic 表由 init 脚本创建，可能先于本迁移存在，统一用
     ADD COLUMN IF NOT EXISTS / CREATE TABLE IF NOT EXISTS；
  3. 数据集用（datasource_id, schema_name, table_name）三元组表达，与现有
     meta_* 模型一致，不引入独立 dataset 表；
  4. 既有列不再另起同义列：时间字段沿用 default_time_field，维度沿用
     dimensions，固定过滤沿用 default_filters，别名沿用 synonyms；
  5. asyncpg 不支持一次发送多条语句，DDL 逐条 op.execute。
"""

from __future__ import annotations

from collections.abc import Iterable

from alembic import op

# 版本标识：up=0008 / down=0007
revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

# ── 指标卡新增列（语义层设计.md §3）：单条 ALTER 多子句 ──
_METRIC_ALTER = """
ALTER TABLE IF EXISTS semantic.meta_metric
  ADD COLUMN IF NOT EXISTS biz_name TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS table_name TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS family_id TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS discriminator TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS confusable_with TEXT[] NOT NULL DEFAULT '{}',
  ADD COLUMN IF NOT EXISTS examples TEXT[] NOT NULL DEFAULT '{}',
  ADD COLUMN IF NOT EXISTS formula JSONB,
  ADD COLUMN IF NOT EXISTS source_type TEXT NOT NULL DEFAULT 't1'
      CHECK (source_type IN ('t1', 'realtime')),
  ADD COLUMN IF NOT EXISTS is_additive BOOLEAN NOT NULL DEFAULT TRUE,
  ADD COLUMN IF NOT EXISTS unit TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS output_format TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS effective_from DATE,
  ADD COLUMN IF NOT EXISTS semantic_binding TEXT NOT NULL DEFAULT ''
"""

# ── 列注释：(列名, 注释) ──
_METRIC_COMMENTS = [
    ("biz_name", "展示用业务名（name 为唯一英文标识）"),
    ("table_name", "度量来源物理表名（一期单表度量）"),
    ("family_id", "指标族：同业务概念的多口径归一族，召回先收族"),
    ("discriminator", "判别字段/判别说明：生成澄清问句的依据"),
    ("confusable_with", "易混指标名清单，强制登记"),
    ("examples", "示例问法（>=3 条）"),
    ("formula", "派生指标公式树（ADD/SUBTRACT/MULTIPLY/DIVIDE），基础度量为 NULL"),
    ("source_type", "服务类型：t1=离线预聚合（一期）/ realtime=实时（预留）"),
    ("is_additive", "可加性：不可加度量禁止跨组聚合"),
    ("unit", "度量单位（元/人/件/%）"),
    ("output_format", "表达格式：percent 等"),
    ("effective_from", "口径生效日（空=长期有效）"),
    ("semantic_binding", "指标定义稳定版本哈希，进契约/指纹/快照"),
]

# ── 行权限策略（语义层设计.md §4.1）──
_ROW_POLICY = [
    """
    CREATE TABLE IF NOT EXISTS semantic.meta_row_policy (
      id            BIGSERIAL PRIMARY KEY,
      datasource_id BIGINT      NOT NULL REFERENCES semantic.meta_datasource(id) ON DELETE CASCADE,
      schema_name   TEXT        NOT NULL DEFAULT '',
      table_name    TEXT        NOT NULL,
      scope_type    TEXT        NOT NULL
                    CHECK (scope_type IN ('dept', 'self', 'custom')),
      scope_field   TEXT        NOT NULL,
      scope_rule    JSONB       NOT NULL DEFAULT '{}'::jsonb,
      subject_type  TEXT        NOT NULL DEFAULT 'role'
                    CHECK (subject_type IN ('role', 'user', 'all')),
      subject_id    TEXT        NOT NULL DEFAULT '',
      enabled       BOOLEAN     NOT NULL DEFAULT TRUE,
      created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
      updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
      UNIQUE (datasource_id, schema_name, table_name, subject_type, subject_id, scope_type)
    )
    """,
    "COMMENT ON TABLE semantic.meta_row_policy IS "
    "'行权限策略：编译期注入谓词，与用户筛选 AND 交集，同字段强制覆盖'",
    "COMMENT ON COLUMN semantic.meta_row_policy.scope_field IS "
    "'权限字段（如 dept_code），主表须物理冗余，注册期强校验'",
    "COMMENT ON COLUMN semantic.meta_row_policy.scope_rule IS "
    '\'规则来源：{from:"role_scope",field:"dept_code"} 或 {self:"emp_id"}\'',
    "COMMENT ON COLUMN semantic.meta_row_policy.subject_type IS "
    "'授权对象：role=角色 / user=用户 / all=全体'",
    "CREATE INDEX IF NOT EXISTS idx_meta_row_policy_tbl "
    "ON semantic.meta_row_policy (datasource_id, schema_name, table_name)",
    "CREATE INDEX IF NOT EXISTS idx_meta_row_policy_subject "
    "ON semantic.meta_row_policy (subject_type, subject_id)",
]

# ── 列权限策略（语义层设计.md §4.2）──
_COLUMN_POLICY = [
    """
    CREATE TABLE IF NOT EXISTS semantic.meta_column_policy (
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
    """,
    "COMMENT ON TABLE semantic.meta_column_policy IS "
    "'列权限策略：hidden 不进 Scan 与模型上下文；masked 按规则脱敏后返回'",
    "COMMENT ON COLUMN semantic.meta_column_policy.mask_rule IS "
    "'脱敏规则：hash / truncate / null'",
    "CREATE INDEX IF NOT EXISTS idx_meta_column_policy_tbl "
    "ON semantic.meta_column_policy (datasource_id, schema_name, table_name)",
]

_DROP_COLUMNS = """
ALTER TABLE IF EXISTS semantic.meta_metric
  DROP COLUMN IF EXISTS biz_name,
  DROP COLUMN IF EXISTS table_name,
  DROP COLUMN IF EXISTS family_id,
  DROP COLUMN IF EXISTS discriminator,
  DROP COLUMN IF EXISTS confusable_with,
  DROP COLUMN IF EXISTS examples,
  DROP COLUMN IF EXISTS formula,
  DROP COLUMN IF EXISTS source_type,
  DROP COLUMN IF EXISTS is_additive,
  DROP COLUMN IF EXISTS unit,
  DROP COLUMN IF EXISTS output_format,
  DROP COLUMN IF EXISTS effective_from,
  DROP COLUMN IF EXISTS semantic_binding
"""


def _run(statements: Iterable[str]) -> None:
    """逐条执行 DDL（asyncpg 不支持多语句一次提交）。"""
    for sql in statements:
        op.execute(sql)


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError("semantic schema 迁移仅支持 PostgreSQL")
    op.execute(_METRIC_ALTER)
    _run(f"COMMENT ON COLUMN semantic.meta_metric.{col} IS '{text}'" for col, text in _METRIC_COMMENTS)
    _run(_ROW_POLICY)
    _run(_COLUMN_POLICY)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS semantic.meta_column_policy")
    op.execute("DROP TABLE IF EXISTS semantic.meta_row_policy")
    op.execute(_DROP_COLUMNS)
