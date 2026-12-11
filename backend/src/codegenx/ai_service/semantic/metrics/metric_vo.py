"""指标卡出参：管理端列表与编辑弹窗消费的全部模板字段（前端驼峰）。"""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import Field

from shared.schema.common import CamelBaseModel


class MetricExpressionVO(CamelBaseModel):
    """结构化度量定义：聚合一个已登记的物理列。"""

    field: str
    aggregator: str
    additive: bool = True


class MetricVO(CamelBaseModel):
    id: int
    name: str
    biz_name: str = Field(default="", alias="bizName")
    schema_name: str = Field(alias="schemaName")
    table_name: str = Field(default="", alias="tableName")
    grain: str = ""
    expression: MetricExpressionVO | None = None
    formula: dict[str, Any] | None = None
    synonyms: list[str]
    definition: str
    default_filters: str = Field(alias="defaultFilters")
    default_time_field: str = Field(alias="defaultTimeField")
    dimensions: list[str]
    family_id: str = Field(default="", alias="familyId")
    discriminator: str = ""
    confusable_with: list[str] = Field(default_factory=list, alias="confusableWith")
    examples: list[str] = Field(default_factory=list)
    source_type: str = Field(default="t1", alias="sourceType")
    is_additive: bool = Field(default=True, alias="isAdditive")
    unit: str = ""
    output_format: str = Field(default="", alias="outputFormat")
    effective_from: date | None = Field(default=None, alias="effectiveFrom")
    owner: str = ""
    version: int = 1
    status: str
    semantic_binding: str = Field(default="", alias="semanticBinding")
