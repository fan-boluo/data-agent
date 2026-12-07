from __future__ import annotations

from pydantic import Field

from shared.schema.common import CamelBaseModel


class DatasetRef(CamelBaseModel):
    """一条业务库授权引用：dbName + schemaName，完整标识为 db.schema。"""

    db_name: str = Field(alias="dbName")
    schema_name: str = Field(alias="schemaName")


class AppDatasetsUpdateRequest(CamelBaseModel):
    """覆盖式更新项目业务库授权。"""

    app_id: str = Field(alias="appId")
    datasets: list[DatasetRef] = Field(default_factory=list)
