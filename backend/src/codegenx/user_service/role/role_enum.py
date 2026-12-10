"""role 子包常量：用户角色编码枚举，供权限判定与成员展示分支复用。"""

from enum import StrEnum


class UserRole(StrEnum):
    """用户角色编码；StrEnum 成员可直接作为字符串使用，兼容现有字段与查询。"""

    USER = "user"
    ADMIN = "admin"
    PROJECT_ADMIN = "project_admin"
    BIZ_DB_ADMIN = "biz_db_admin"


BUILTIN_ROLE_CODES = frozenset(UserRole)

# 成员写在 user.user_role（JWT/守卫不变），不落 user_role 绑定表
LEGACY_ROLE_CODES = frozenset({UserRole.USER, UserRole.ADMIN})
