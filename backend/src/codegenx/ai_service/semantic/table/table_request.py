"""表入参：表级字段的管理端维护（前端驼峰 alias）。"""

from __future__ import annotations

from pydantic import Field

from shared.schema.common import CamelBaseModel


class TableUpdateRequest(CamelBaseModel):
    """表级字段：注释/业务描述由管理员维护，保存即生效（后端自动置为已审核）。"""

    comment: str = ""
    business_desc: str = Field(default="", alias="businessDesc")
