"""指标查询域 ORM 声明：查询契约与执行快照（PG 元数据库）。

表结构真源：init/semantic_schema.sql §9/§10；表仍在 semantic schema，
只归属指标查询域，本期不迁 schema（空表迁移无收益）。

约定：语义层资产表声明在 tables/semantic.py；本文件只放执行产物表，
不纳入 alembic target_metadata，迁移手写。
"""

from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from shared.models.orm_utils import jsonb_default, now_default, tstz_column


class MetricQueryBase(DeclarativeBase):
    """指标查询域 ORM 基类（表位于 semantic schema）。"""

    metadata = sa.MetaData(schema="semantic")


metadata = MetricQueryBase.metadata


class QueryContract(MetricQueryBase):
    """查询契约：intent/归一化结果/确定性 SQL/参数/指纹。"""

    __tablename__ = "query_contract"
    __table_args__ = (
        sa.CheckConstraint("status IN ('compiled', 'rejected', 'fallback')", name="query_contract_status_check"),
        {"comment": "查询契约：编译产物 + 门禁报告；rejected 行用于失败回放"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True)
    user_id: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="")
    app_id: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="")
    session_id: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="")
    turn_id: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="轮次（当前=request_id）")
    datasource_id: Mapped[int | None] = mapped_column(sa.BigInteger, nullable=True)
    datasource: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="")
    intent_json: Mapped[Any] = mapped_column(JSONB, nullable=False, server_default=jsonb_default("{}"))
    contract_json: Mapped[Any] = mapped_column(JSONB, nullable=False, server_default=jsonb_default("{}"))
    resolved_sql: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="")
    params: Mapped[Any] = mapped_column(JSONB, nullable=False, server_default=jsonb_default("[]"))
    result_fingerprint: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="结果指纹")
    status: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="compiled")
    error_code: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="")
    gate_report: Mapped[Any] = mapped_column(JSONB, nullable=False, server_default=jsonb_default("[]"))
    created_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())


class QuerySnapshot(MetricQueryBase):
    """执行快照：行数/数据版本/指纹，支撑口径一致性与回归比对。"""

    __tablename__ = "query_snapshot"
    __table_args__ = {"comment": "执行快照：契约执行结果的客观事实"}

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True)
    turn_id: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="")
    contract_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("semantic.query_contract.id", ondelete="CASCADE"), nullable=False
    )
    row_count: Mapped[int] = mapped_column(sa.Integer, nullable=False, server_default="0")
    data_version: Mapped[str] = mapped_column(
        sa.Text, nullable=False, server_default="", comment="数据版本（分区/更新日）"
    )
    result_fingerprint: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="")
    result_ref: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="结果存放引用")
    created_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())
