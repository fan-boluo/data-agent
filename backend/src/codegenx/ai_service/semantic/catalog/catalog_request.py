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


class RelationUpdateRequest(CamelBaseModel):
    """关系边核验：仅允许切换 verified。"""

    verified: bool
