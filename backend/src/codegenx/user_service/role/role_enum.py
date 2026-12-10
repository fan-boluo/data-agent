"""role 子包常量：用户角色编码 / 角色类型枚举，供权限判定与角色管理复用。"""

from enum import StrEnum


class UserRole(StrEnum):
    """用户角色编码；StrEnum 成员可直接作为字符串使用，兼容现有字段与查询。"""

    USER = "user"
    ADMIN = "admin"
    PROJECT_ADMIN = "project_admin"
    BIZ_DB_ADMIN = "biz_db_admin"


class RoleType(StrEnum):
    """角色类型：系统内置 / 业务自定义。"""

    SYSTEM = "系统"
    BUSINESS = "业务"


BUILTIN_ROLE_CODES = frozenset(UserRole)

# 需要授予内置角色的用户：注册/添加用户时默认授予 user；项目创建人授予 project_admin
DEFAULT_ROLE_CODE = UserRole.USER
MANAGEABLE_ROLE_CODES = frozenset({UserRole.ADMIN, UserRole.BIZ_DB_ADMIN})
