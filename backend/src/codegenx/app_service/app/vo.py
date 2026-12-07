from __future__ import annotations

from pydantic import Field

from codegenx.app_service.dataset.vo import AppDatasetVO
from shared.schema.common import LongIdModel, TimeModel


class AppVO(LongIdModel, TimeModel):
    app_name: str | None = Field(default=None, alias="appName")
    owner: str | None = None  # 属主用户ID（user_xxxx）
    owner_name: str | None = Field(default=None, alias="ownerName")  # 属主用户名，前端直接展示
    schema_name: str | None = Field(default=None, alias="schemaName")  # 项目自建 schema 名（非业务库）
    datasets: list[AppDatasetVO] = Field(default_factory=list)  # 项目可访问的业务库授权
