from __future__ import annotations

from pydantic import Field

from shared.schema.common import CamelBaseModel


class AppMemberAddRequest(CamelBaseModel):
    app_id: str = Field(alias="appId")
    user_id: str | None = Field(default=None, alias="userId")
    # 邀请时可传用户账号，二选一
    user_account: str | None = Field(default=None, alias="userAccount")


class AppMemberRemoveRequest(CamelBaseModel):
    app_id: str = Field(alias="appId")
    user_id: str = Field(alias="userId")


class AppMemberBatchAddRequest(CamelBaseModel):
    """批量添加项目成员（前端多选后一次提交）。"""

    app_id: str = Field(alias="appId")
    user_ids: list[str] = Field(alias="userIds")


class AppMemberBatchAddResult(CamelBaseModel):
    added_count: int = Field(alias="addedCount")
    skipped_count: int = Field(alias="skippedCount")
    skipped_user_ids: list[str] = Field(default_factory=list, alias="skippedUserIds")
