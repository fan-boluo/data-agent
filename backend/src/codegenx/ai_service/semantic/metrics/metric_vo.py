"""指标卡出参：列表与编辑弹窗实际消费的字段（前端驼峰）。"""

from __future__ import annotations

from pydantic import Field

from shared.schema.common import CamelBaseModel


class MetricVO(CamelBaseModel):
    id: int
    name: str
    schema_name: str = Field(alias="schemaName")
    expression: str
    synonyms: list[str]
    definition: str
    default_filters: str = Field(alias="defaultFilters")
    default_time_field: str = Field(alias="defaultTimeField")
    dimensions: list[str]
    status: str
