"""删除 meta_datasource / meta_schema 的死字段。

背景：数据源身份与连接信息的唯一真源已移至 db.postgres.dataset_catalog
（DatasetConfig 目录），语义层 meta_datasource 降级为采集落库的 FK 锚点 +
运行态 enabled 开关；以下字段自目录化后无任何读取方：
  - meta_datasource.dialect（固定 postgres，方言由链路约定）
  - meta_datasource.dsn_secret_ref（连接串真源在目录，运行态只按名解析）
  - meta_datasource.description（采集写入的 label 无人读）
  - meta_schema.description（无人读写）

约定沿用 0008：幂等（IF EXISTS），DDL 逐条执行（asyncpg 不支持一次发多条）。
"""

from __future__ import annotations

from alembic import op

# 版本标识：up=0011 / down=0010
revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

_DROP_COLUMNS = (
    ("semantic", "meta_datasource", "dialect", "TEXT NOT NULL DEFAULT 'postgres'"),
    ("semantic", "meta_datasource", "dsn_secret_ref", "TEXT NOT NULL DEFAULT ''"),
    ("semantic", "meta_datasource", "description", "TEXT NOT NULL DEFAULT ''"),
    ("semantic", "meta_schema", "description", "TEXT NOT NULL DEFAULT ''"),
)


def upgrade() -> None:
    for schema, table, column, _ in _DROP_COLUMNS:
        op.execute(f'ALTER TABLE IF EXISTS {schema}.{table} DROP COLUMN IF EXISTS "{column}"')


def downgrade() -> None:
    for schema, table, column, ddl in _DROP_COLUMNS:
        op.execute(f'ALTER TABLE IF EXISTS {schema}.{table} ADD COLUMN IF NOT EXISTS "{column}" {ddl}')
