from __future__ import annotations

from datetime import datetime

from pydantic import Field

from shared.schema.common import LongIdModel


class LoginUserVO(LongIdModel):
    user_account: str | None = Field(default=None, alias="userAccount")
    user_name: str | None = Field(default=None, alias="userName")
    user_profile: str | None = Field(default=None, alias="userProfile")
    user_role: str | None = Field(default=None, alias="userRole")
    role_codes: list[str] = Field(default_factory=list, alias="roleCodes")
    create_time: datetime | None = Field(default=None, alias="createTime")
    update_time: datetime | None = Field(default=None, alias="updateTime")


class UserVO(LongIdModel):
    user_account: str | None = Field(default=None, alias="userAccount")
    user_name: str | None = Field(default=None, alias="userName")
    user_profile: str | None = Field(default=None, alias="userProfile")
    user_role: str | None = Field(default=None, alias="userRole")
    role_codes: list[str] = Field(default_factory=list, alias="roleCodes")
    create_time: datetime | None = Field(default=None, alias="createTime")
