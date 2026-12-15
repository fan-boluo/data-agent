"""关系边入参：关系边核验的管理端维护（前端驼峰 alias）。"""

from __future__ import annotations

from pydantic import Field

from shared.schema.common import CamelBaseModel


class RelationUpdateRequest(CamelBaseModel):
    """关系边核验：仅允许切换 verified。"""

    verified: bool


class RelationBatchUpdateRequest(CamelBaseModel):
    """按数据源批量核验关系边：可传 relationIds 精确控制，或不传则按 verified 状态全量翻转。"""

    datasource_id: int = Field(alias="datasourceId")
    verified: bool
    relation_ids: list[int] | None = Field(default=None, alias="relationIds")
