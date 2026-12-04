"""0001 评测平台基线：全量建立评测域 4 张表与索引。

适用：
  - 全新库：alembic -c backend/alembic_eval.ini upgrade head 直接建齐；
  - 存量库（表已由 init/*.sql 建好）：stamp head 登记版本、跳过建表。
包含已并入基线的幂等迁移列：error_type / efficiency / table_recall / cancel_requested。
"""

from __future__ import annotations

from alembic import op

from db.postgres.tables import telemetry as models

# 评测域基线（首个版本，无上游）
revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 基线 = models.py 全量建表（4 张表 + 全部索引/约束）
    models.metadata.create_all(op.get_bind())


def downgrade() -> None:
    # 按依赖逆序删表：items → runs → cases → datasets
    bind = op.get_bind()
    for name in reversed(models.EVAL_TABLES):
        models.metadata.tables[f"telemetry.{name}"].drop(bind)
