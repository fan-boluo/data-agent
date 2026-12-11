"""指标卡入参：管理端新增与口径更新（前端驼峰 alias）。

expression 为结构化度量 {field, aggregator, additive}，非 SQL 文本
（语义层设计.md §3）。aggregator 在 Pydantic 层即用枚举收敛为封闭集合，
service/repo 不再接触自由表达式字符串。
"""

from __future__ import annotations

from pydantic import Field, field_validator

from shared.schema.common import CamelBaseModel

# 与 gates._METRIC_AGGREGATORS 对齐；此处做入参收敛，门禁做编译期兜底
_AGGREGATORS = ("SUM", "COUNT", "COUNT_DISTINCT", "AVG", "MAX", "MIN")


class MetricExpressionRequest(CamelBaseModel):
    """结构化度量定义：聚合一个已登记的物理列。"""

    field: str = Field(min_length=1)
    aggregator: str
    additive: bool = True

    @field_validator("aggregator")
    @classmethod
    def _normalize_aggregator(cls, value: str) -> str:
        normalized = str(value or "").strip().upper()
        if normalized not in _AGGREGATORS:
            raise ValueError(f"aggregator 必须是 {list(_AGGREGATORS)} 之一")
        return normalized


class MetricCreateRequest(CamelBaseModel):
    datasource_id: int = Field(alias="datasourceId")
    name: str
    schema_name: str = Field(default="", alias="schemaName")
    expression: MetricExpressionRequest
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
    expression: MetricExpressionRequest | None = None
    synonyms: list[str] | None = None
    definition: str | None = None
    default_filters: str | None = Field(default=None, alias="defaultFilters")
    default_time_field: str | None = Field(default=None, alias="defaultTimeField")
    dimensions: list[str] | None = None
    status: str | None = None
