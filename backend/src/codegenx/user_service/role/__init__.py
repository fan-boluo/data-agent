"""role 子包公共 API：re-export 本子业务用例，供 api 层与跨域 service 调用。"""

from codegenx.user_service.role.role_enum import RoleType, UserRole
from codegenx.user_service.role.service import (
    active_role_codes,
    add_member,
    add_role,
    grant_project_admin,
    grant_role,
    list_member_vos,
    list_role_vos,
    remove_member,
    set_members,
)

__all__ = [
    "active_role_codes",
    "add_member",
    "add_role",
    "grant_project_admin",
    "grant_role",
    "list_member_vos",
    "list_role_vos",
    "remove_member",
    "RoleType",
    "set_members",
    "UserRole",
]
