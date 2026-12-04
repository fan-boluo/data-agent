"""人工复核出参（待复核清单 + 标注记录 + 提交回执）。"""

from __future__ import annotations

from datetime import datetime

from pydantic import Field

from shared.schema.common import CamelBaseModel


class PendingReviewItem(CamelBaseModel):
    """待复核题目（EX=0 且尚无人工标注，有 trace 才能标注）。"""

    case_id: int
    trace_id: str | None = None
    error_type: str = ""
    case_code: str = ""
    question: str = ""


class ReviewScoreInfo(CamelBaseModel):
    """一条人工标注（eval_scores，evaluator='human'）。"""

    trace_id: str
    case_id: int | None = None
    name: str
    value: float | None = None
    comment: str = ""
    created_at: datetime | None = None


class ReviewResultResponse(CamelBaseModel):
    """复核提交回执（service 组装，驼峰 key 为既有协议）。"""

    run_id: int = Field(alias="runId")
    case_id: int = Field(alias="caseId")
    reviews: list[ReviewScoreInfo] = []
