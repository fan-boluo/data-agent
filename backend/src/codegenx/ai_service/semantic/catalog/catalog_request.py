"""表信息入参：表、列、关系边的管理端维护（前端驼峰 alias）。"""

from __future__ import annotations

from typing import Any

from pydantic import Field

from shared.schema.common import CamelBaseModel


class TableUpdateRequest(CamelBaseModel):
    """表级字段：注释/业务描述由管理员维护，保存即生效（后端自动置为已审核）。"""

    comment: str = ""
    business_desc: str = Field(default="", alias="businessDesc")


class ColumnUpdateRequest(CamelBaseModel):
    """列级标注：整行覆盖的稳定写入单元；role 是门禁依据，value_domain 支持列表或映射。"""

    role: str
    default_agg: str = Field(default="", alias="defaultAgg")
    synonyms: list[str] = Field(default_factory=list)
    value_domain: Any = Field(default=None, alias="valueDomain")


class ColumnBatchUpdateItem(ColumnUpdateRequest):
    """批量标注单项：id 定位列，其余字段与单列更新一致。"""

    id: int


class ColumnBatchUpdateRequest(CamelBaseModel):
    """整表列标注一次性提交；空列表视为无改动。"""

    columns: list[ColumnBatchUpdateItem]


class RelationUpdateRequest(CamelBaseModel):
    """关系边核验：仅允许切换 verified。"""

    verified: bool


class RelationBatchUpdateRequest(CamelBaseModel):
    """按数据源批量核验关系边：可传 relationIds 精确控制，或不传则按 verified 状态全量翻转。"""

    datasource_id: int = Field(alias="datasourceId")
    verified: bool
    relation_ids: list[int] | None = Field(default=None, alias="relationIds")
