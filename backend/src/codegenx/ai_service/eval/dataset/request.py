"""题集 + 版本管理入参。"""

from __future__ import annotations

from pydantic import Field

from shared.schema.common import CamelBaseModel


class DatasetUpsertRequest(CamelBaseModel):
    """题集新建/编辑请求。"""

    name: str = Field(min_length=1, max_length=100)
    description: str = ""


class VersionPublishRequest(CamelBaseModel):
    """发布版本：说明 + 来源（manual / import）。"""

    remark: str = ""
    source: str = Field(default="manual", max_length=20)
