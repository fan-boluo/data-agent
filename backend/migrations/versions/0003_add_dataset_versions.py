"""题集版本管理：新增 eval_dataset_versions / eval_case_versions，eval_runs 增 dataset_version_id。

背景（docs/评测设计.md 12.1.3）：run 结果需可复现，题集后续修订不应影响历史 run 的归因与对比。
发布版本时把题目行级快照到 eval_case_versions；run 绑定 dataset_version_id 后从快照取题，
为空时沿用存量口径（直读 eval_cases 当前草稿）。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# 版本标识：up=0003 / down=0002
revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None

# eval_runs 新增外键：显式命名，downgrade 才能精确删除
_FK_RUN_VERSION = "eval_runs_dataset_version_id_fkey"


def upgrade() -> None:
    op.create_table(
        'eval_dataset_versions',
        sa.Column('id', sa.BigInteger(), nullable=False, comment='自增主键'),
        sa.Column('dataset_id', sa.BigInteger(), nullable=False, comment='所属题集'),
        sa.Column('version_no', sa.Integer(), nullable=False, comment='题集内版本号（从 1 递增）'),
        sa.Column('case_count', sa.Integer(), server_default=sa.text('0'), nullable=False, comment='快照题目数（含 draft）'),
        sa.Column('source', sa.Text(), server_default='manual', nullable=False, comment='发布来源：manual / import'),
        sa.Column('remark', sa.Text(), server_default='', nullable=False, comment='发布说明'),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False, comment='发布时间'),
        sa.ForeignKeyConstraint(['dataset_id'], ['telemetry.eval_datasets.id'], name='eval_dataset_versions_dataset_id_fkey'),
        sa.PrimaryKeyConstraint('id'),
        schema='telemetry',
        comment='题集版本：发布时快照题目，历史 run 绑定版本后不受题集修订影响',
    )
    op.create_index('uq_dataset_versions_no', 'eval_dataset_versions',
                    ['dataset_id', 'version_no'], unique=True, schema='telemetry')

    op.create_table(
        'eval_case_versions',
        sa.Column('id', sa.BigInteger(), nullable=False, comment='自增主键'),
        sa.Column('version_id', sa.BigInteger(), nullable=False, comment='所属版本（级联删除）'),
        sa.Column('case_id', sa.BigInteger(), nullable=False, comment='原 eval_cases.id'),
        sa.Column('case_code', sa.Text(), server_default='', nullable=False, comment='题目 ID'),
        sa.Column('question', sa.Text(), nullable=False, comment='题面'),
        sa.Column('answer_type', sa.Text(), server_default='sql', nullable=False, comment='sql / text'),
        sa.Column('db_name', sa.Text(), server_default='', nullable=False, comment='目标业务库'),
        sa.Column('difficulty', sa.Text(), server_default='', nullable=False, comment='easy / medium / hard'),
        sa.Column('domain', sa.Text(), server_default='', nullable=False, comment='业务域'),
        sa.Column('biz_intention', sa.Text(), server_default='', nullable=False, comment='业务意图'),
        sa.Column('category', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False, comment='SQL 技术标签数组'),
        sa.Column('knowledge_id', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False, comment='关联知识点'),
        sa.Column('business_tags', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False, comment='业务标签'),
        sa.Column('tables_used', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False, comment='必需表集合'),
        sa.Column('split', sa.Text(), server_default='dev', nullable=False, comment='dev / test'),
        sa.Column('status', sa.Text(), server_default='draft', nullable=False, comment='快照时的题目状态'),
        sa.Column('sql_query', sa.Text(), server_default='', nullable=False, comment='SQL 题参考 SQL'),
        sa.Column('sql_compare', postgresql.JSONB(astext_type=sa.Text()), nullable=True, comment='比对配置 {columns,rows,values}'),
        sa.Column('efficiency', sa.Boolean(), server_default=sa.text('false'), nullable=False, comment='是否计计划成本指标'),
        sa.Column('expected_result', postgresql.JSONB(astext_type=sa.Text()), nullable=True, comment='快照时已固化的参考结果 {columns,rows,row_count}'),
        sa.Column('text_config', postgresql.JSONB(astext_type=sa.Text()), nullable=True, comment='文本题判定要点 {expectation,must_mention,must_not}'),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False, comment='快照时间'),
        sa.ForeignKeyConstraint(['version_id'], ['telemetry.eval_dataset_versions.id'],
                                name='eval_case_versions_version_id_fkey', ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        schema='telemetry',
        comment='题集版本内题目快照：case 全字段 + version_id（不存整包 JSONB）',
    )
    op.create_index('uq_case_versions_version_case', 'eval_case_versions',
                    ['version_id', 'case_id'], unique=True, schema='telemetry')

    op.add_column('eval_runs', sa.Column(
        'dataset_version_id', sa.BigInteger(), nullable=True,
        comment='绑定版本快照；空=按当前草稿题集执行（存量 run 口径）'), schema='telemetry')
    op.create_foreign_key(
        _FK_RUN_VERSION, 'eval_runs', 'eval_dataset_versions',
        ['dataset_version_id'], ['id'],
        source_schema='telemetry', referent_schema='telemetry', ondelete='SET NULL')


def downgrade() -> None:
    op.drop_constraint(_FK_RUN_VERSION, 'eval_runs', schema='telemetry', type_='foreignkey')
    op.drop_column('eval_runs', 'dataset_version_id', schema='telemetry')
    op.drop_index('uq_case_versions_version_case', table_name='eval_case_versions', schema='telemetry')
    op.drop_table('eval_case_versions', schema='telemetry')
    op.drop_index('uq_dataset_versions_no', table_name='eval_dataset_versions', schema='telemetry')
    op.drop_table('eval_dataset_versions', schema='telemetry')
