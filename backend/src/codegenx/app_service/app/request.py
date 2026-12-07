from __future__ import annotations

from pydantic import Field

from codegenx.app_service.dataset.request import DatasetRef
from shared.schema.common import CamelBaseModel, PageRequest


class AppAddRequest(CamelBaseModel):
    app_name: str = Field(alias="appName")
    schema_name: str | None = Field(default=None, alias="schemaName")
    # 可访问业务库授权；未传时按 PUBLIC_DATASETS 全量授权（存量行为）
    datasets: list[DatasetRef] | None = None


class AppUpdateRequest(CamelBaseModel):
    id: str  # app_xxxx 前缀字符串
    app_name: str | None = Field(default=None, alias="appName")
    # 可选：随项目信息一起更新业务库授权；None 表示不改授权
    datasets: list[DatasetRef] | None = None


class AppAdminUpdateRequest(CamelBaseModel):
    id: str  # app_xxxx 前缀字符串
    app_name: str | None = Field(default=None, alias="appName")
    datasets: list[DatasetRef] | None = None


class AppQueryRequest(PageRequest):
    id: str | None = None
    app_name: str | None = Field(default=None, alias="appName")
