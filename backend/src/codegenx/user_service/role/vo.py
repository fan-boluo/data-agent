from __future__ import annotations

from datetime import datetime

from pydantic import Field

from shared.schema.common import CamelBaseModel


class RoleVO(CamelBaseModel):
    id: str
    role_code: str = Field(alias="roleCode")
    role_name: str = Field(alias="roleName")
    role_type: str = Field(alias="roleType")
    description: str | None = Field(default=None)
    member_count: int = Field(default=0, alias="memberCount")
    create_time: datetime | None = Field(default=None, alias="createTime")


class RoleMemberVO(CamelBaseModel):
    user_id: str = Field(alias="userId")
    user_account: str = Field(alias="userAccount")
    user_name: str | None = Field(default=None, alias="userName")
    user_role: str | None = Field(default=None, alias="userRole")
