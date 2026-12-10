"""指标卡入参：管理端新增与口径更新（前端驼峰 alias）。"""

from __future__ import annotations

from pydantic import Field

from shared.schema.common import CamelBaseModel


class MetricCreateRequest(CamelBaseModel):
    datasource_id: int = Field(alias="datasourceId")
    name: str
    schema_name: str = Field(default="", alias="schemaName")
    expression: str
    synonyms: list[str] = Field(default_factory=list)
    definition: str = ""
    default_filters: str = Field(default="", alias="defaultFilters")
    default_time_field: str = Field(default="", alias="defaultTimeField")
    dimensions: list[str] = Field(default_factory=list)
    status: str = "draft"


class MetricUpdateRequest(CamelBaseModel):
    """指标卡部分更新：只有传入的字段会被写入。"""

    name: str | None = None
    schema_name: str | None = Field(default=None, alias="schemaName")
    expression: str | None = None
    synonyms: list[str] | None = None
    definition: str | None = None
    default_filters: str | None = Field(default=None, alias="defaultFilters")
    default_time_field: str | None = Field(default=None, alias="defaultTimeField")
    dimensions: list[str] | None = None
    status: str | None = None
