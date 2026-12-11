"""指标卡 expression 由自由 SQL 文本升级为结构化度量对象。

真源：init/semantic_schema.sql（§6 / §11 已同步，重装库与迁移结果一致）。

设计（docs/语义层设计.md §3）：
  expression 承载"绑定数据集 + 结构化度量定义"，
  值为 {field, aggregator(SUM/COUNT/COUNT_DISTINCT/AVG/MAX/MIN), additive} 封闭集合，
  不允许自由表达式（字段名沿用 expression，但值是结构化对象，非 SQL 文本）。
  这样编译器从封闭集合渲染受控 SQL，杜绝表达式入口的注入面。

约定沿用既有迁移：幂等（判列类型再转），DDL 逐条 execute（asyncpg 不支持一次多条）。
表为空，历史 SQL 文本无法自动翻译为结构化对象，统一落 '{}' 由运营重录。
"""

from __future__ import annotations

from alembic import op

# 版本标识：up=0013 / down=0012
revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

_EXPR_COMMENT = (
    "COMMENT ON COLUMN semantic.meta_metric.expression IS "
    "'结构化度量定义 {field, aggregator, additive}，非 SQL 文本"
    "（aggregator ∈ SUM/COUNT/COUNT_DISTINCT/AVG/MAX/MIN）'"
)

# text -> jsonb：先按正则判断旧值是否已是 JSON 对象文本，是则保留，否则落空对象
_TO_JSONB = """
DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
     WHERE table_schema = 'semantic' AND table_name = 'meta_metric'
       AND column_name = 'expression' AND data_type = 'text'
  ) THEN
    ALTER TABLE semantic.meta_metric ALTER COLUMN expression DROP DEFAULT;
    ALTER TABLE semantic.meta_metric
      ALTER COLUMN expression TYPE JSONB
        USING CASE WHEN expression ~ '^\\s*\\{' THEN expression::jsonb ELSE '{}'::jsonb END;
    ALTER TABLE semantic.meta_metric ALTER COLUMN expression SET DEFAULT '{}'::jsonb;
  END IF;
END $$;
"""

# jsonb -> text：回填为 JSON 文本（空对象落空串，保持旧代码可读）
_TO_TEXT = """
DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
     WHERE table_schema = 'semantic' AND table_name = 'meta_metric'
       AND column_name = 'expression' AND data_type = 'jsonb'
  ) THEN
    ALTER TABLE semantic.meta_metric ALTER COLUMN expression DROP DEFAULT;
    ALTER TABLE semantic.meta_metric
      ALTER COLUMN expression TYPE TEXT
        USING CASE WHEN expression = '{}'::jsonb THEN '' ELSE expression::text END;
    ALTER TABLE semantic.meta_metric ALTER COLUMN expression SET DEFAULT '';
  END IF;
END $$;
"""


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError("semantic schema 迁移仅支持 PostgreSQL")
    op.execute(_TO_JSONB)
    op.execute(_EXPR_COMMENT)


def downgrade() -> None:
    op.execute(_TO_TEXT)
    op.execute(
        "COMMENT ON COLUMN semantic.meta_metric.expression IS "
        "'SQL 片段，如 sum(CASE WHEN status=1 THEN amount ELSE 0 END)'"
    )
