from __future__ import annotations

from typing import Any

from pydantic import ConfigDict, Field, field_serializer, field_validator

from db.postgres.dataset_catalog import BizDatasetConfig, resolve
from shared.schema.common import CamelBaseModel


class UserAIRequest(CamelBaseModel):
    # validate_assignment：网关/评测层后置注入白名单时，字符串同样走解析与授权收敛
    model_config = ConfigDict(populate_by_name=True, from_attributes=True, validate_assignment=True)

    app_id: str = Field(alias="appId")
    # 身份一律由路由层从 JWT 登录态覆写（历史默认值 "userx" 已删，防止会话/工作区挂错用户）
    user_id: str = Field(default="", alias="userId")
    message: str
    session_id: str = Field(default="", alias="sessionId")
    trace_id: str = Field(default="", alias="traceId")
    request_id: str = Field(default="", alias="requestId")
    client_version: str = Field(default="ai-service", alias="clientVersion")
    schema_name: str | None = Field(default=None, alias="schemaName")  # 项目自建 schema 名（文件隔离，非业务数据集）
    # 业务数据集一律用目录配置对象承载；前端仍传 'db.schema' 字符串，由校验器解析
    available_ds: list[BizDatasetConfig] = Field(default_factory=list, alias="availableDs")
    current_ds: BizDatasetConfig | None = Field(default=None, alias="currentDs")
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("available_ds", mode="before")
    @classmethod
    def _parse_available_ds(cls, value: Any) -> list[BizDatasetConfig]:
        result: list[BizDatasetConfig] = []
        for item in value or ():
            cfg = resolve(item)
            if cfg is not None and cfg not in result:
                result.append(cfg)
        return result

    @field_validator("current_ds", mode="before")
    @classmethod
    def _parse_current_ds(cls, value: Any) -> BizDatasetConfig | None:
        return resolve(value)

    # 出线仍为 'db.schema' 字符串：前端零改动，且日志/落盘不泄漏连接配置
    @field_serializer("available_ds")
    def _serialize_available_ds(self, value: list[BizDatasetConfig]) -> list[str]:
        return [ds.full_name for ds in value]

    @field_serializer("current_ds")
    def _serialize_current_ds(self, value: BizDatasetConfig | None) -> str | None:
        return value.full_name if value else None


class AiServiceStopRequest(CamelBaseModel):
    app_id: str = Field(alias="appId")
    user_id: str | None = Field(default=None, alias="userId")
    session_id: str = Field(alias="sessionId")
    trace_id: str | None = Field(default=None, alias="traceId")
    request_id: str | None = Field(default=None, alias="requestId")
    reason: str | None = None


class AiServiceStopResponse(CamelBaseModel):
    accepted: bool
    session_id: str = Field(alias="sessionId")
    stopped_request_count: int = Field(alias="stoppedRequestCount")
    dropped_request_count: int = Field(alias="droppedRequestCount")
    active_request_ids: list[str] = Field(default_factory=list, alias="activeRequestIds")
    dropped_request_ids: list[str] = Field(default_factory=list, alias="droppedRequestIds")
    active_step_ids: list[str] = Field(default_factory=list, alias="activeTurnIds")


class SessionListItem(CamelBaseModel):
    session_id: str
    first_message: str
    create_time: str
