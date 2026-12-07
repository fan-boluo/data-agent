from __future__ import annotations

from pydantic import Field

from shared.schema.common import CamelBaseModel, PageRequest


class UserRegisterRequest(CamelBaseModel):
    user_account: str = Field(alias="userAccount")  # 别名适应前端参数
    user_password: str = Field(alias="userPassword")
    check_password: str = Field(alias="checkPassword")
    user_name: str = Field(alias="userName", min_length=1)  # 注册用户名必填，不再默认"无名"


class UserLoginRequest(CamelBaseModel):
    user_account: str = Field(alias="userAccount")
    user_password: str = Field(alias="userPassword")


class UserAddRequest(CamelBaseModel):
    user_name: str = Field(alias="userName", min_length=1)  # 添加用户时用户名必填，不再默认"无名"
    user_account: str
    user_password: str | None = Field(default=None, alias="userPassword")
    user_profile: str | None = Field(default=None, alias="userProfile")
    user_role: str | None = Field(default=None, alias="userRole")


class UserUpdateRequest(CamelBaseModel):
    id: str  # user_xxxx
    user_name: str | None = Field(default=None, alias="userName")
    user_profile: str | None = Field(default=None, alias="userProfile")
    user_role: str | None = Field(default=None, alias="userRole")


class UserQueryRequest(PageRequest):
    id: str | None = None
    user_name: str | None = Field(default=None, alias="userName")
    user_account: str | None = Field(default=None, alias="userAccount")
    user_profile: str | None = Field(default=None, alias="userProfile")
    user_role: str | None = Field(default=None, alias="userRole")
