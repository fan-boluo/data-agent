"""指标卡内部 DTO：service 与 repository 之间的指标卡写入单元。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any


@dataclass(frozen=True)
class MetricDTO:
    """新建时的完整口径单元；部分更新时未传字段为 None（repo 跳过）。

    字段与《指标卡录入模板.json》对齐；version / semantic_binding 由 repo 维护，
    不由 DTO 传入。expression 与 formula 二选一（基础度量 / 派生指标）。
    """

    name: str | None = None
    biz_name: str | None = None
    schema_name: str | None = None
    table_name: str | None = None
    grain: str | None = None
    # 结构化度量 {field, aggregator, additive}
    expression: dict[str, Any] | None = None
    formula: dict[str, Any] | None = None
    synonyms: list[str] | None = None
    definition: str | None = None
    default_filters: str | None = None
    default_time_field: str | None = None
    dimensions: list[str] | None = None
    family_id: str | None = None
    discriminator: str | None = None
    confusable_with: list[str] | None = None
    examples: list[str] | None = None
    source_type: str | None = None
    is_additive: bool | None = None
    unit: str | None = None
    output_format: str | None = None
    effective_from: date | None = None
    owner: str | None = None
    status: str | None = None
