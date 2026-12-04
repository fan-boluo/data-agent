"""run 对比出参（service 组装，驼峰 key 为既有前端协议）。"""

from __future__ import annotations

from typing import Any

from pydantic import Field

from shared.schema.common import CamelBaseModel


class MetricDiff(CamelBaseModel):
    """单指标对比（None 表示该侧无数据，不参与比较）。"""

    current: float | None = None
    compare: float | None = None


class CaseComparePair(CamelBaseModel):
    """同题双 run 对照（修复/回归清单项）。"""

    case_id: int = Field(alias="caseId")
    question: str = ""
    compare_ex: float | None = Field(default=None, alias="compareEx")
    current_ex: float | None = Field(default=None, alias="currentEx")
    compare_error_type: str = Field(default="", alias="compareErrorType")
    current_error_type: str = Field(default="", alias="currentErrorType")
    compare_submission: str = Field(default="", alias="compareSubmission")
    current_submission: str = Field(default="", alias="currentSubmission")


class CaseUnchangedItem(CamelBaseModel):
    """结果不变的题。"""

    case_id: int = Field(alias="caseId")
    question: str = ""
    ex: float | None = None


class CompareSummary(CamelBaseModel):
    """对比统计。"""

    fixed: int = 0
    broken: int = 0
    unchanged: int = 0


class CompareResponse(CamelBaseModel):
    """双 run 对比结果：指标 diff + 逐题修复/回归 + 提交内容对照。"""

    run_id: int = Field(alias="runId")
    run_name: str = Field(default="", alias="runName")
    compare_run_id: int = Field(alias="compareRunId")
    compare_run_name: str = Field(default="", alias="compareRunName")
    compare_source: str = Field(default="baseline", alias="compareSource")
    dataset_version_id: int | None = Field(default=None, alias="datasetVersionId")
    compare_dataset_version_id: int | None = Field(default=None, alias="compareDatasetVersionId")
    metrics: dict[str, Any] = {}
    fixed: list[CaseComparePair] = []
    broken: list[CaseComparePair] = []
    unchanged: list[CaseUnchangedItem] = []
    summary: CompareSummary
