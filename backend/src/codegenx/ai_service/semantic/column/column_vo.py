"""列卡出参：列标注弹窗行与指标表单列选项（前端驼峰）。"""

from __future__ import annotations

from typing import Any

from pydantic import Field

from shared.schema.common import CamelBaseModel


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
