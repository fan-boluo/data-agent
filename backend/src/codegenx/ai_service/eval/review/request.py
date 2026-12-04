"""人工复核入参（前端驼峰 alias）。"""

from __future__ import annotations

from pydantic import Field

from shared.schema.common import CamelBaseModel


class ReviewRequest(CamelBaseModel):
    """人工复核：分析/回复质量分（1~5，可选）+ 评语 + 判定纠错标记。"""

    analysis_score: float | None = Field(default=None, ge=1, le=5, alias="analysisScore")
    answer_score: float | None = Field(default=None, ge=1, le=5, alias="answerScore")
    comment: str = Field(default="", max_length=2000)
    misjudge: str = ""  # 空=不标记；agent_correct / gold_wrong
