"""关系边出参：关系边列表行（前端驼峰）。"""

from __future__ import annotations

from pydantic import Field

from shared.schema.common import CamelBaseModel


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
