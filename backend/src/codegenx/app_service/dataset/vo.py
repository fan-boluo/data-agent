from __future__ import annotations

from pydantic import Field

from shared.schema.common import CamelBaseModel


class AppDatasetVO(CamelBaseModel):
    """项目业务库授权（回显）。"""

    db_name: str = Field(alias="dbName")
    schema_name: str = Field(alias="schemaName")
    label: str | None = None
