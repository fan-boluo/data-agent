"""评分域内部 DTO：评分结果 + eval_scores 行契约（CLI 报告复用）。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from shared.schema.common import CamelBaseModel


class ScoreResultDTO(CamelBaseModel):
    """单题评分结果：正确性 + 失败分类 + 报告指标。"""

    ex: float = 0.0
    valid: float = 0.0
    error_type: str = ""
    detail: str = ""
    skipped: bool = False
    pred_rows: int = 0
    efficiency: dict[str, Any] | None = None
    table_recall: dict[str, Any] | None = None


class EvalScoreDTO(CamelBaseModel):
    """eval_scores 一行（读）。"""

    id: int | None = None
    trace_id: str
    case_id: int | None = None
    name: str
    value: float | None = None
    comment: str = ""
    evaluator: str = ""
    created_at: datetime | None = None


class EvalScoreInputDTO(CamelBaseModel):
    """eval_scores 一条待写入评分（trace/evaluator 由调用方给定）。"""

    case_id: int | None = None
    name: str
    value: float | None = None
    comment: str = ""
