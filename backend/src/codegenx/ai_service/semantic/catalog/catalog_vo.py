"""表信息出参：只保留管理端页面实际消费的字段（前端驼峰）。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field

from shared.schema.common import CamelBaseModel


class DatasourceVO(CamelBaseModel):
    """仓库下拉与采集页最后采集时间。"""

    id: int
    name: str
    last_crawl_at: datetime | None = Field(default=None, alias="lastCrawlAt")


class SchemaVO(CamelBaseModel):
    """模式下拉：模式名 + 有效表数量。"""

    name: str
    table_total: int = Field(alias="tableTotal")


class TableVO(CamelBaseModel):
    """表列表行：标注进度与人工维护字段。"""

    id: int
    schema_name: str = Field(alias="schemaName")
    name: str
    comment: str
    business_desc: str = Field(alias="businessDesc")
    column_total: int = Field(alias="columnTotal")
    column_annotated: int = Field(alias="columnAnnotated")


class ColumnVO(CamelBaseModel):
    """列标注弹窗行：类型/注释做提示，角色/聚合/同义词/值域可编辑。"""

    id: int
    name: str
    data_type: str = Field(alias="dataType")
    comment: str
    role: str
    default_agg: str | None = Field(default=None, alias="defaultAgg")
    synonyms: list[str]
    value_domain: Any = Field(default=None, alias="valueDomain")


class ColumnOptionVO(CamelBaseModel):
    """指标表单列选项：只需要列名与角色。"""

    name: str
    role: str


class RelationVO(CamelBaseModel):
    """关系边列表行。"""

    id: int
    rel_type: str = Field(alias="relType")
    confidence: float
    verified: bool
    from_schema: str = Field(alias="fromSchema")
    from_table: str = Field(alias="fromTable")
    from_columns: list[str] = Field(alias="fromColumns")
    to_schema: str = Field(alias="toSchema")
    to_table: str = Field(alias="toTable")
    to_columns: list[str] = Field(alias="toColumns")
