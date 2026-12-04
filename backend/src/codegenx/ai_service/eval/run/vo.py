"""评测任务出参（run/item 等 repo 直出字段保持 snake_case；service 组装响应沿用既有驼峰 key）。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field

from shared.schema.common import CamelBaseModel


class RunCreateResponse(CamelBaseModel):
    """新建任务回执（service 组装，驼峰 key 为既有协议）。"""

    run_id: int = Field(alias="runId")
    name: str
    dataset_id: int = Field(alias="datasetId")
    dataset_version_id: int | None = Field(default=None, alias="datasetVersionId")


class CancelRunResponse(CamelBaseModel):
    """取消任务回执（runId 为字符串，与既有协议一致）。"""

    run_id: str = Field(alias="runId")
    status: str


class RunInfo(CamelBaseModel):
    """评测运行全字段（eval_runs 行）。"""

    id: int
    dataset_id: int
    dataset_version_id: int | None = None
    name: str = ""
    status: str = "pending"
    cancel_requested: bool = False
    source: str = "api"
    baseline_run_id: int | None = None
    limit_count: int = 0
    case_total: int = 0
    case_done: int = 0
    case_failed: int = 0
    metrics: dict[str, Any] = {}
    report_md: str | None = None
    error: str | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class RunItemInfo(CamelBaseModel):
    """逐题结果 + 题面（list_items 行；JSONB 列为对象）。"""

    id: int
    run_id: int
    case_id: int
    trace_id: str | None = None
    status: str = "pending"
    ex: float | None = None
    ves: float | None = None
    valid_sql: float | None = None
    category: str = ""
    error_type: str = ""
    detail: str | None = None
    steps: int | None = None
    tool_calls: int | None = None
    tool_failures: int | None = None
    context_usage: float | None = None
    duration_ms: float | None = None
    efficiency: dict[str, Any] | None = None
    table_recall: dict[str, Any] | None = None
    error: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    # 题面（join 题目/版本快照）
    case_code: str = ""
    question: str = ""
    difficulty: str = ""
    case_category: list[str] | None = None
    answer_type: str = "sql"
    db_name: str = ""


class RunDetailResponse(CamelBaseModel):
    """run 详情：进度 + 指标 + 逐题结果。"""

    run: RunInfo
    items: list[RunItemInfo]


class RunItemDetailResponse(RunItemInfo):
    """单题详情：逐题结果 + 判定配置 + trace 链路 + 人工标注。"""

    sql_query: str = ""
    sql_compare: dict[str, Any] | None = None
    tables_used: list[str] | None = None
    expected_result: dict[str, Any] | None = None
    text_config: dict[str, Any] | None = None
    spans: list[dict[str, Any]] = []
    semantics: list[dict[str, Any]] = []
    reviews: list[dict[str, Any]] = []
