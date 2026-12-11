"""指标卡入参：管理端新增与口径更新（前端驼峰 alias）。

字段与《指标卡录入模板.json》对齐。expression 为结构化度量
{field, aggregator, additive}，非 SQL 文本；formula 为派生指标公式树，
二者只能填一个。aggregator / formula.op 在 Pydantic 层收敛为封闭集合，
service 层再兜底一次（防止绕过 HTTP 的内部调用）。
"""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import Field, field_validator, model_validator

from shared.schema.common import CamelBaseModel

# 与 gates._METRIC_AGGREGATORS 对齐；此处做入参收敛，门禁做编译期兜底
_AGGREGATORS = ("SUM", "COUNT", "COUNT_DISTINCT", "AVG", "MAX", "MIN")
_STATUSES = ("draft", "verified", "deprecated")
_SOURCE_TYPES = ("t1", "realtime")
_FORMULA_OPS = ("ADD", "SUBTRACT", "MULTIPLY", "DIVIDE")


def _check_formula(value: dict[str, Any] | None) -> dict[str, Any] | None:
    if value is None:
        return None
    if not isinstance(value, dict) or not value:
        raise ValueError("formula 必须是非空公式树对象")
    op = str(value.get("op") or "").strip().upper()
    if op not in _FORMULA_OPS:
        raise ValueError(f"formula.op 必须是 {list(_FORMULA_OPS)} 之一")
    return {**value, "op": op}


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
    """新建指标卡：基础度量填 expression，派生指标填 formula。"""

    datasource_id: int = Field(alias="datasourceId")
    name: str
    biz_name: str = Field(default="", alias="bizName")
    schema_name: str = Field(default="", alias="schemaName")
    table_name: str = Field(default="", alias="tableName")
    grain: str = ""
    expression: MetricExpressionRequest | None = None
    formula: dict[str, Any] | None = None
    synonyms: list[str] = Field(default_factory=list)
    definition: str = ""
    default_filters: str = Field(default="", alias="defaultFilters")
    default_time_field: str = Field(default="", alias="defaultTimeField")
    dimensions: list[str] = Field(default_factory=list)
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
    status: str = "draft"

    @field_validator("status")
    @classmethod
    def _check_status(cls, value: str) -> str:
        if value not in _STATUSES:
            raise ValueError(f"status 必须是 {list(_STATUSES)} 之一")
        return value

    @field_validator("source_type")
    @classmethod
    def _check_source_type(cls, value: str) -> str:
        if value not in _SOURCE_TYPES:
            raise ValueError(f"sourceType 必须是 {list(_SOURCE_TYPES)} 之一")
        return value

    @field_validator("formula")
    @classmethod
    def _validate_formula(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        return _check_formula(value)

    @model_validator(mode="after")
    def _require_one_definition(self) -> MetricCreateRequest:
        if (self.expression is None) == (self.formula is None):
            raise ValueError("expression 与 formula 必须且只能填一个")
        return self


class MetricUpdateRequest(CamelBaseModel):
    """指标卡部分更新：只有传入的字段会被写入。"""

    name: str | None = None
    biz_name: str | None = Field(default=None, alias="bizName")
    schema_name: str | None = Field(default=None, alias="schemaName")
    table_name: str | None = Field(default=None, alias="tableName")
    grain: str | None = None
    expression: MetricExpressionRequest | None = None
    formula: dict[str, Any] | None = None
    synonyms: list[str] | None = None
    definition: str | None = None
    default_filters: str | None = Field(default=None, alias="defaultFilters")
    default_time_field: str | None = Field(default=None, alias="defaultTimeField")
    dimensions: list[str] | None = None
    family_id: str | None = Field(default=None, alias="familyId")
    discriminator: str | None = None
    confusable_with: list[str] | None = Field(default=None, alias="confusableWith")
    examples: list[str] | None = None
    source_type: str | None = Field(default=None, alias="sourceType")
    is_additive: bool | None = Field(default=None, alias="isAdditive")
    unit: str | None = None
    output_format: str | None = Field(default=None, alias="outputFormat")
    effective_from: date | None = Field(default=None, alias="effectiveFrom")
    owner: str | None = None
    status: str | None = None

    @field_validator("status")
    @classmethod
    def _check_status(cls, value: str | None) -> str | None:
        if value is not None and value not in _STATUSES:
            raise ValueError(f"status 必须是 {list(_STATUSES)} 之一")
        return value

    @field_validator("source_type")
    @classmethod
    def _check_source_type(cls, value: str | None) -> str | None:
        if value is not None and value not in _SOURCE_TYPES:
            raise ValueError(f"sourceType 必须是 {list(_SOURCE_TYPES)} 之一")
        return value

    @field_validator("formula")
    @classmethod
    def _validate_formula(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        return _check_formula(value)
