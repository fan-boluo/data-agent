"""就绪判定出参：每个 schema 的等级、缺口与底层计数（前端驼峰）。"""

from __future__ import annotations

from pydantic import Field

from shared.schema.common import CamelBaseModel


class ReadinessCheckVO(CamelBaseModel):
    """单项判定：通过与否 + 面向运营的说明。"""

    name: str
    passed: bool
    detail: str


class SchemaReadinessVO(CamelBaseModel):
    """单个 schema 的就绪画像。"""

    schema_name: str = Field(alias="schemaName")
    level: str
    checks: list[ReadinessCheckVO]
    gaps: list[str]
    table_total: int = Field(alias="tableTotal")
    table_verified: int = Field(alias="tableVerified")
    column_total: int = Field(alias="columnTotal")
    column_annotated: int = Field(alias="columnAnnotated")
    verified_metric: str = Field(default="", alias="verifiedMetric")
    verified_metric_count: int = Field(default=0, alias="verifiedMetricCount")
    relation_verified: bool = Field(default=False, alias="relationVerified")
    freshness_tables: int = Field(default=0, alias="freshnessTables")


class DatasourceReadinessVO(CamelBaseModel):
    """数据源就绪总览：等级取各 schema 的最高值。"""

    datasource: str
    level: str
    schemas: list[SchemaReadinessVO]
