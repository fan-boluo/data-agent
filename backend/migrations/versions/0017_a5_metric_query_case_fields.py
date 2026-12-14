"""A5：题集题目加问数标注列 track + metric_query（在线表与版本快照表）。

真源：init/telemetry_schema.sql（eval_cases）+ init/eval_schema.sql（eval_case_versions），
本节内容已同步，重装库与迁移结果一致。

背景（docs/问数题集扩充规范.md、问数TODO.md A5）：
  A5 题集标注新增 track（sql / metric_query）与 metric_query（整块 JSONB），
  由 eval/case 的 Schema/入库链写入。不落列会导致 track/metric_query 被静默丢弃，
  B1/C3 拿不到 gold_slots 与 should_clarify 标注。用单个 JSONB 装整块，
  C2 回流新增 discriminator_used 等字段时无需再迁移。

约定：幂等（IF NOT EXISTS），DDL 逐条 execute（asyncpg 不支持多条）；
  两表都加列，保证历史版本快照与在线题目字段一致。
"""

from __future__ import annotations

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

_ADD_ONLINE = """
ALTER TABLE IF EXISTS telemetry.eval_cases
  ADD COLUMN IF NOT EXISTS track TEXT NOT NULL DEFAULT 'sql'
"""
_ADD_ONLINE_MQ = """
ALTER TABLE IF EXISTS telemetry.eval_cases
  ADD COLUMN IF NOT EXISTS metric_query JSONB
"""
_COMMENT_ONLINE = """
COMMENT ON COLUMN telemetry.eval_cases.track IS
  '题轨：sql（Text2SQL 基线）/ metric_query（问数）'
"""
_COMMENT_ONLINE_MQ = """
COMMENT ON COLUMN telemetry.eval_cases.metric_query IS
  '问数标注 {gold_metric_ids,gold_slots,should_clarify,answer_expected,clarify_candidate_ids}'
"""

_ADD_VERSION = """
ALTER TABLE IF EXISTS telemetry.eval_case_versions
  ADD COLUMN IF NOT EXISTS track TEXT NOT NULL DEFAULT 'sql'
"""
_ADD_VERSION_MQ = """
ALTER TABLE IF EXISTS telemetry.eval_case_versions
  ADD COLUMN IF NOT EXISTS metric_query JSONB
"""
_COMMENT_VERSION = """
COMMENT ON COLUMN telemetry.eval_case_versions.track IS '题轨：sql / metric_query'
"""
_COMMENT_VERSION_MQ = """
COMMENT ON COLUMN telemetry.eval_case_versions.metric_query IS '问数标注快照'
"""


def upgrade() -> None:
    op.execute(_ADD_ONLINE)
    op.execute(_ADD_ONLINE_MQ)
    op.execute(_COMMENT_ONLINE)
    op.execute(_COMMENT_ONLINE_MQ)
    op.execute(_ADD_VERSION)
    op.execute(_ADD_VERSION_MQ)
    op.execute(_COMMENT_VERSION)
    op.execute(_COMMENT_VERSION_MQ)


def downgrade() -> None:
    op.execute("ALTER TABLE IF EXISTS telemetry.eval_case_versions DROP COLUMN IF EXISTS metric_query")
    op.execute("ALTER TABLE IF EXISTS telemetry.eval_case_versions DROP COLUMN IF EXISTS track")
    op.execute("ALTER TABLE IF EXISTS telemetry.eval_cases DROP COLUMN IF EXISTS metric_query")
    op.execute("ALTER TABLE IF EXISTS telemetry.eval_cases DROP COLUMN IF EXISTS track")
