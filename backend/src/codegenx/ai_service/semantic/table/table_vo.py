"""表列出参：只保留管理端页面实际消费的字段（前端驼峰）。"""

from __future__ import annotations

from pydantic import Field

from shared.schema.common import CamelBaseModel


class TableVO(CamelBaseModel):
    """表列表行：标注进度与人工维护字段。"""

    id: int
    schema_name: str = Field(alias="schemaName")
    name: str
    comment: str
    business_desc: str = Field(alias="businessDesc")
    column_total: int = Field(alias="columnTotal")
    column_annotated: int = Field(alias="columnAnnotated")
