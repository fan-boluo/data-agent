from __future__ import annotations

from datetime import datetime

from pydantic import Field

from shared.schema.common import CamelBaseModel


class AppMemberVO(CamelBaseModel):
    app_id: str | None = Field(default=None, alias="appId")
    user_id: str | None = Field(default=None, alias="userId")
    user_name: str | None = Field(default=None, alias="userName")
    user_account: str | None = Field(default=None, alias="userAccount")
    create_time: datetime | None = Field(default=None, alias="createTime")
