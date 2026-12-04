"""telemetry schema 表结构声明（评测域 + trace 只读表）。

评测域 7 张表：
  - telemetry.eval_datasets / eval_cases：题集与题目（draft/verified 状态机）
  - telemetry.eval_dataset_versions / eval_case_versions：发布版本与题目行级快照
  - telemetry.eval_runs / eval_run_items：评测运行与逐题结果
  - telemetry.eval_scores：评分与反馈（评测脚本 / LLM judge / 人工复核）

trace 系列 3 张表（评测只读消费，写入主体在 trace 模块）：
  - telemetry.traces：一次根事件骨架
  - telemetry.trace_spans：span 树（llm/tool/retrieval）
  - telemetry.tool_semantics：工具调用语义（execute_postgresql / submit_answer）

表结构真源：init/telemetry_schema.sql
约定：本文件是 telemetry schema 唯一声明处，alembic 与评测域 ORM 共用这一份 metadata；
评测业务包（codegenx.ai_service.eval）只做查询与编排，不再各自声明表结构。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from shared.models.orm_utils import jsonb_default, now_default, tstz_column


class TelemetryBase(DeclarativeBase):
    """telemetry schema ORM 基类。"""

    metadata = sa.MetaData(schema="telemetry")


metadata = TelemetryBase.metadata


# ------------------------------------------------------------
# telemetry.eval_datasets：评测题集
# ------------------------------------------------------------
class EvalDataset(TelemetryBase):
    __tablename__ = "eval_datasets"
    __table_args__ = (
        sa.UniqueConstraint("name", name="eval_datasets_name_key"),
        {"comment": "评测题集（如开源 Spider/BIRD 子集或自建题）"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True, comment="自增主键")
    name: Mapped[str] = mapped_column(sa.Text, nullable=False, comment="题集名（唯一）")
    description: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="题集说明")
    created_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="创建时间"
    )


# ------------------------------------------------------------
# telemetry.eval_cases：标准题集题目
# ------------------------------------------------------------
class EvalCase(TelemetryBase):
    __tablename__ = "eval_cases"
    __table_args__ = (
        sa.Index("uq_cases_dataset_case_code", "dataset_id", "case_code", unique=True),
        sa.Index("idx_cases_dataset_status", "dataset_id", "status"),
        {"comment": "标准题集题目（新格式）：入库回填 expected_result，评分只读库中结果"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True, comment="自增主键")
    dataset_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("telemetry.eval_datasets.id"), nullable=False, comment="所属题集"
    )
    case_code: Mapped[str] = mapped_column(
        sa.Text, nullable=False, server_default="", comment="题目 ID（JSON id，如 car_biz_001）"
    )
    question: Mapped[str] = mapped_column(sa.Text, nullable=False, comment="题面")
    answer_type: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="sql", comment="sql / text")
    db_name: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="目标业务库（JSON db）")
    difficulty: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="easy / medium / hard")
    domain: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="业务域")
    biz_intention: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="业务意图")
    # JSONB 列注解统一用 Any，避免运行期无关的类型争议
    category: Mapped[Any] = mapped_column(
        JSONB, nullable=False, server_default=jsonb_default("[]"), comment="SQL 技术标签数组"
    )
    knowledge_id: Mapped[Any] = mapped_column(
        JSONB, nullable=False, server_default=jsonb_default("[]"), comment="关联知识点"
    )
    business_tags: Mapped[Any] = mapped_column(
        JSONB, nullable=False, server_default=jsonb_default("[]"), comment="业务标签"
    )
    tables_used: Mapped[Any] = mapped_column(
        JSONB, nullable=False, server_default=jsonb_default("[]"), comment="正确回答必须引用的表（表召回率校验）"
    )
    split: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="dev", comment="dev / test")
    status: Mapped[str] = mapped_column(
        sa.Text, nullable=False, server_default="draft", comment="draft（待校验）/ verified（可评测）"
    )
    sql_query: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="SQL 题参考 SQL")
    sql_compare: Mapped[Any | None] = mapped_column(JSONB, comment="比对配置 {columns,rows,values}")
    efficiency: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default=sa.text("false"), comment="是否计计划成本指标"
    )
    expected_result: Mapped[Any | None] = mapped_column(
        JSONB, comment="{columns,rows,row_count}；null=未完成入库（评测跳过告警）；文本题恒 null"
    )
    text_config: Mapped[Any | None] = mapped_column(JSONB, comment="文本题判定要点 {expectation,must_mention,must_not}")
    created_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="创建时间"
    )
    updated_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="更新时间"
    )


# ------------------------------------------------------------
# telemetry.eval_dataset_versions：题集版本（发布时行级快照，run 绑定版本保证结果可复现）
# ------------------------------------------------------------
class EvalDatasetVersion(TelemetryBase):
    __tablename__ = "eval_dataset_versions"
    __table_args__ = (
        sa.Index("uq_dataset_versions_no", "dataset_id", "version_no", unique=True),
        {"comment": "题集版本：发布时快照题目，历史 run 绑定版本后不受题集修订影响"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True, comment="自增主键")
    dataset_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("telemetry.eval_datasets.id"), nullable=False, comment="所属题集"
    )
    version_no: Mapped[int] = mapped_column(sa.Integer, nullable=False, comment="题集内版本号（从 1 递增）")
    case_count: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("0"), comment="快照题目数（含 draft）"
    )
    source: Mapped[str] = mapped_column(
        sa.Text, nullable=False, server_default="manual", comment="发布来源：manual / import"
    )
    remark: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="发布说明")
    created_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="发布时间"
    )


# ------------------------------------------------------------
# telemetry.eval_case_versions：版本内题目行级快照（case 全字段，便于单题查询与版本 diff）
# ------------------------------------------------------------
class EvalCaseVersion(TelemetryBase):
    __tablename__ = "eval_case_versions"
    __table_args__ = (
        sa.Index("uq_case_versions_version_case", "version_id", "case_id", unique=True),
        {"comment": "题集版本内题目快照：case 全字段 + version_id（不存整包 JSONB）"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True, comment="自增主键")
    version_id: Mapped[int] = mapped_column(
        sa.BigInteger,
        sa.ForeignKey("telemetry.eval_dataset_versions.id", ondelete="CASCADE"),
        nullable=False,
        comment="所属版本（级联删除）",
    )
    # 原题目 id：不设外键，题目被删后快照仍需保留（历史 run 可溯源）
    case_id: Mapped[int] = mapped_column(sa.BigInteger, nullable=False, comment="原 eval_cases.id")
    case_code: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="题目 ID")
    question: Mapped[str] = mapped_column(sa.Text, nullable=False, comment="题面")
    answer_type: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="sql", comment="sql / text")
    db_name: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="目标业务库")
    difficulty: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="easy / medium / hard")
    domain: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="业务域")
    biz_intention: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="业务意图")
    category: Mapped[Any] = mapped_column(
        JSONB, nullable=False, server_default=jsonb_default("[]"), comment="SQL 技术标签数组"
    )
    knowledge_id: Mapped[Any] = mapped_column(
        JSONB, nullable=False, server_default=jsonb_default("[]"), comment="关联知识点"
    )
    business_tags: Mapped[Any] = mapped_column(
        JSONB, nullable=False, server_default=jsonb_default("[]"), comment="业务标签"
    )
    tables_used: Mapped[Any] = mapped_column(
        JSONB, nullable=False, server_default=jsonb_default("[]"), comment="必需表集合"
    )
    split: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="dev", comment="dev / test")
    status: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="draft", comment="快照时的题目状态")
    sql_query: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="SQL 题参考 SQL")
    sql_compare: Mapped[Any | None] = mapped_column(JSONB, comment="比对配置 {columns,rows,values}")
    efficiency: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default=sa.text("false"), comment="是否计计划成本指标"
    )
    expected_result: Mapped[Any | None] = mapped_column(
        JSONB, comment="快照时已固化的参考结果 {columns,rows,row_count}"
    )
    text_config: Mapped[Any | None] = mapped_column(JSONB, comment="文本题判定要点 {expectation,must_mention,must_not}")
    created_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="快照时间"
    )


# ------------------------------------------------------------
# telemetry.eval_runs：一次评测运行（题集快照 + 进度 + 6 维汇总指标 + Markdown 报告）
# ------------------------------------------------------------
class EvalRun(TelemetryBase):
    __tablename__ = "eval_runs"
    __table_args__ = (
        sa.Index("idx_eval_runs_dataset", "dataset_id", sa.text("created_at DESC")),
        sa.Index("idx_eval_runs_status", "status", sa.text("created_at DESC")),
        {"comment": "一次评测运行：题集快照、进度、6 维汇总指标与 Markdown 报告"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True, comment="自增主键")
    dataset_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("telemetry.eval_datasets.id"), nullable=False, comment="评测题集"
    )
    dataset_version_id: Mapped[int | None] = mapped_column(
        sa.BigInteger,
        sa.ForeignKey("telemetry.eval_dataset_versions.id", ondelete="SET NULL"),
        comment="绑定版本快照；空=按当前草稿题集执行（存量 run 口径）",
    )
    name: Mapped[str] = mapped_column(
        sa.Text, nullable=False, server_default="", comment="运行名（默认 数据集-时间戳）"
    )
    status: Mapped[str] = mapped_column(
        sa.Text, nullable=False, server_default="pending", comment="pending/queued/running/completed/failed/cancelled"
    )
    cancel_requested: Mapped[bool] = mapped_column(
        sa.Boolean,
        nullable=False,
        server_default=sa.text("false"),
        comment="取消标志：running 任务由 worker 在题目间隙检查后终止",
    )
    source: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="api", comment="api / cli")
    baseline_run_id: Mapped[int | None] = mapped_column(
        sa.BigInteger, sa.ForeignKey("telemetry.eval_runs.id", ondelete="SET NULL"), comment="对比基线"
    )
    limit_count: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("0"), comment="本次最多跑几题，0=全量"
    )
    case_total: Mapped[int] = mapped_column(sa.Integer, nullable=False, server_default=sa.text("0"), comment="题目总数")
    case_done: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("0"), comment="已完成题数"
    )
    case_failed: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("0"), comment="失败题数"
    )
    metrics: Mapped[Any] = mapped_column(
        JSONB, nullable=False, server_default=jsonb_default(), comment="6 维汇总 + 失败归类"
    )
    report_md: Mapped[str | None] = mapped_column(sa.Text, comment="汇总报告（Markdown，失败归因）")
    error: Mapped[str | None] = mapped_column(sa.Text, comment="运行级异常")
    started_at: Mapped[datetime | None] = mapped_column(tstz_column(), comment="开始时间")
    ended_at: Mapped[datetime | None] = mapped_column(tstz_column(), comment="结束时间")
    created_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="创建时间"
    )
    updated_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="更新时间"
    )


# ------------------------------------------------------------
# telemetry.eval_run_items：run 内逐题结果（case × run）
#   评分列与 eval_scores 同口径，另加 trace 派生维度（步数/耗时/工具失败/上下文）
# ------------------------------------------------------------
class EvalRunItem(TelemetryBase):
    __tablename__ = "eval_run_items"
    __table_args__ = (
        sa.UniqueConstraint("run_id", "case_id", name="eval_run_items_run_id_case_id_key"),
        sa.Index("idx_eval_items_run", "run_id", "status"),
        {"comment": "评测逐题结果：正确性 + error_type + trace 派生的步数、耗时、工具失败率、上下文占用"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True, comment="自增主键")
    run_id: Mapped[int] = mapped_column(
        sa.BigInteger,
        sa.ForeignKey("telemetry.eval_runs.id", ondelete="CASCADE"),
        nullable=False,
        comment="所属 run（级联删除）",
    )
    case_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("telemetry.eval_cases.id"), nullable=False, comment="对应题目"
    )
    trace_id: Mapped[str | None] = mapped_column(sa.Text, comment="重放产生的 trace（失败可空）")
    status: Mapped[str] = mapped_column(
        sa.Text, nullable=False, server_default="pending", comment="pending/running/done/failed"
    )
    ex: Mapped[float | None] = mapped_column(sa.DOUBLE_PRECISION, comment="执行准确率（0~1）")
    ves: Mapped[float | None] = mapped_column(sa.DOUBLE_PRECISION, comment="有效执行分数")
    valid_sql: Mapped[float | None] = mapped_column(sa.DOUBLE_PRECISION, comment="SQL 合法性（0/1）")
    category: Mapped[str] = mapped_column(
        sa.Text, nullable=False, server_default="", comment="兼容旧字段，新流程写 error_type"
    )
    error_type: Mapped[str] = mapped_column(
        sa.Text, nullable=False, server_default="", comment="错误分类：response_type_error/syntax_error/..."
    )
    detail: Mapped[str | None] = mapped_column(sa.Text, comment="失败细节（截断）")
    steps: Mapped[int | None] = mapped_column(sa.Integer, comment="llm span 数（agent 决策步数）")
    tool_calls: Mapped[int | None] = mapped_column(sa.Integer, comment="工具调用次数")
    tool_failures: Mapped[int | None] = mapped_column(sa.Integer, comment="工具失败次数")
    context_usage: Mapped[float | None] = mapped_column(sa.DOUBLE_PRECISION, comment="上下文占用峰值（0~1）")
    duration_ms: Mapped[float | None] = mapped_column(sa.DOUBLE_PRECISION, comment="一轮请求耗时")
    efficiency: Mapped[Any | None] = mapped_column(
        JSONB, comment="计划成本指标（设计 4.4，仅报告）：gold_cost/pred_cost/cost_ratio/cost_flag"
    )
    table_recall: Mapped[Any | None] = mapped_column(
        JSONB, comment="表召回率（设计 2.7，仅报告）：recall/covered/missing/expected"
    )
    error: Mapped[str | None] = mapped_column(sa.Text, comment="重放/评分阶段异常")
    created_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="创建时间"
    )
    updated_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="更新时间"
    )


# ------------------------------------------------------------
# telemetry.traces：一次根事件（问答 turn / 后台任务）的骨架
# ------------------------------------------------------------
class Trace(TelemetryBase):
    __tablename__ = "traces"
    __table_args__ = ({"comment": "一次根事件的骨架（问答/后台任务）：细节看 trace_spans"},)

    trace_id: Mapped[str] = mapped_column(sa.Text, primary_key=True, comment="trace id")
    session_id: Mapped[str] = mapped_column(sa.Text, nullable=False, comment="会话 id")
    app_id: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="main", comment="应用 id")
    user_id: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="用户 id")
    event: Mapped[str] = mapped_column(
        sa.Text, nullable=False, server_default="qa", comment="根事件类型：qa / session_summary"
    )
    status: Mapped[str] = mapped_column(
        sa.Text, nullable=False, server_default="running", comment="running/completed/stopped/failed"
    )
    error: Mapped[str | None] = mapped_column(sa.Text, comment="错误信息")
    total_tokens: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("0"), comment="本轮 tokens 合计"
    )
    model: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="本轮主力模型")
    prompt_tokens: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("0"), comment="prompt tokens 累计"
    )
    completion_tokens: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("0"), comment="completion tokens 累计"
    )
    duration_ms: Mapped[float | None] = mapped_column(sa.DOUBLE_PRECISION, comment="耗时毫秒")
    started_at: Mapped[datetime | None] = mapped_column(tstz_column(), comment="开始时间")
    ended_at: Mapped[datetime | None] = mapped_column(tstz_column(), comment="结束时间")
    tags: Mapped[Any] = mapped_column(
        JSONB, nullable=False, server_default=jsonb_default(), comment="tool_calls/context_usage/note 等汇总及外部注入"
    )
    created_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="创建时间"
    )


# ------------------------------------------------------------
# telemetry.trace_spans：span 树（评测数据主体）
# ------------------------------------------------------------
class TraceSpan(TelemetryBase):
    __tablename__ = "trace_spans"
    __table_args__ = ({"comment": "span 树：llm/tool/retrieval 输入输出全量（截断）落库"},)

    span_id: Mapped[str] = mapped_column(sa.Text, primary_key=True, comment="span id")
    trace_id: Mapped[str] = mapped_column(sa.Text, nullable=False, comment="所属 trace")
    parent_span_id: Mapped[str | None] = mapped_column(sa.Text, comment="父 span")
    session_id: Mapped[str] = mapped_column(sa.Text, nullable=False, comment="会话 id")
    turn_id: Mapped[str | None] = mapped_column(sa.Text, comment="request_id")
    op_type: Mapped[str] = mapped_column(sa.Text, nullable=False, comment="turn / llm / tool / retrieval")
    name: Mapped[str] = mapped_column(sa.Text, nullable=False, comment="turn / agent_name / tool_name")
    agent: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="agent 名")
    seq: Mapped[int] = mapped_column(sa.Integer, nullable=False, server_default=sa.text("0"), comment="turn 内时序")
    started_at: Mapped[datetime | None] = mapped_column(tstz_column(), comment="开始时间")
    duration_ms: Mapped[float | None] = mapped_column(sa.DOUBLE_PRECISION, comment="耗时毫秒")
    status: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="ok", comment="ok / error")
    error: Mapped[str | None] = mapped_column(sa.Text, comment="错误信息")
    input: Mapped[Any | None] = mapped_column(JSONB, comment="输入（截断后）")
    output: Mapped[Any | None] = mapped_column(JSONB, comment="输出（截断后）")
    attributes: Mapped[Any] = mapped_column(
        JSONB, nullable=False, server_default=jsonb_default(), comment="model/usage/sql/rows_preview 等"
    )
    created_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="创建时间"
    )


# ------------------------------------------------------------
# telemetry.eval_scores：评分与反馈（评测脚本 / LLM judge / 人工复核）
# ------------------------------------------------------------
class EvalScore(TelemetryBase):
    __tablename__ = "eval_scores"
    __table_args__ = ({"comment": "评分与反馈：评测脚本/LLM judge/人工复核统一写回入口"},)

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True, comment="自增主键")
    trace_id: Mapped[str] = mapped_column(sa.Text, nullable=False, comment="所属 trace")
    name: Mapped[str] = mapped_column(
        sa.Text, nullable=False, comment="EX / VES / valid_sql / user_feedback / llm_judge"
    )
    value: Mapped[float | None] = mapped_column(sa.DOUBLE_PRECISION, comment="评分值（0~1 或数值）")
    comment: Mapped[str | None] = mapped_column(sa.Text, comment="失败归类或反馈文本")
    evaluator: Mapped[str] = mapped_column(
        sa.Text, nullable=False, server_default="", comment="eval_script / llm_judge / human"
    )
    case_id: Mapped[int | None] = mapped_column(sa.BigInteger, comment="关联 eval_cases.id")
    created_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="创建时间"
    )


# ------------------------------------------------------------
# telemetry.tool_semantics：工具调用语义（评测/归因消费）
# ------------------------------------------------------------
class ToolSemantic(TelemetryBase):
    __tablename__ = "tool_semantics"
    __table_args__ = ({"comment": "工具调用语义数据：入参/结果分列，评测归因独立读取入口"},)

    tool_call_id: Mapped[str] = mapped_column(sa.Text, primary_key=True, comment="LLM 调用 id")
    trace_id: Mapped[str] = mapped_column(sa.Text, nullable=False, comment="所属 trace")
    span_id: Mapped[str | None] = mapped_column(sa.Text, comment="执行骨架外联键")
    tool_name: Mapped[str] = mapped_column(sa.Text, nullable=False, comment="工具名")
    success: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default=sa.text("true"), comment="是否成功"
    )
    tool_args: Mapped[Any | None] = mapped_column(JSONB, comment="入参语义")
    tool_result: Mapped[Any | None] = mapped_column(JSONB, comment="结果语义")
    created_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="创建时间"
    )


# 评测域纳入迁移的表（基线迁移与 drift 测试以此遍历；trace 表不参与）
EVAL_TABLES = tuple(
    m.__tablename__
    for m in (EvalDataset, EvalCase, EvalDatasetVersion, EvalCaseVersion, EvalRun, EvalRunItem, EvalScore)
)

__all__ = [
    "EVAL_TABLES",
    "EvalCase",
    "EvalCaseVersion",
    "EvalDataset",
    "EvalDatasetVersion",
    "EvalRun",
    "EvalRunItem",
    "EvalScore",
    "TelemetryBase",
    "ToolSemantic",
    "Trace",
    "TraceSpan",
    "metadata",
]
