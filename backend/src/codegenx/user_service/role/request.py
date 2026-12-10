from __future__ import annotations

from pydantic import Field

from shared.schema.common import CamelBaseModel


class RoleAddRequest(CamelBaseModel):
    role_code: str = Field(alias="roleCode", min_length=2, max_length=64)
    role_name: str = Field(alias="roleName", min_length=1, max_length=64)
    role_type: str = Field(default="业务", alias="roleType", min_length=1, max_length=16)
    description: str | None = Field(default=None, alias="description", max_length=255)


class RoleMemberRequest(CamelBaseModel):
    role_code: str = Field(alias="roleCode", min_length=1)
    user_id: str = Field(alias="userId", min_length=1)


class RoleMembersSetRequest(CamelBaseModel):
    role_code: str = Field(alias="roleCode", min_length=1)
    user_ids: list[str] = Field(default_factory=list, alias="userIds")
