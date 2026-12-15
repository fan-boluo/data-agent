"""列卡入参：列标注的管理端维护（前端驼峰 alias）。"""

from __future__ import annotations

from typing import Any

from pydantic import Field

from shared.schema.common import CamelBaseModel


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
