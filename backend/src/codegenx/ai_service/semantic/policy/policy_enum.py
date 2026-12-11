"""权限子包枚举：主体类型 / 范围类型 / 列策略类型 / 脱敏规则。

与 DDL CHECK 约束一一对应（semantic.role_scope / meta_row_policy / meta_column_policy），
供 service 校验与后续 DTO 定义直接复用；StrEnum 成员可直接当字符串使用。
"""

from enum import StrEnum


class SubjectType(StrEnum):
    """权限主体：role=biz_role.id / user=platform.user.id / all=全体。"""

    ROLE = "role"
    USER = "user"
    ALL = "all"


class ScopeType(StrEnum):
    """数据范围类型：dept=值白名单 / self=运行期取 user_id / custom=表达式预留。"""

    DEPT = "dept"
    SELF = "self"
    CUSTOM = "custom"


class PolicyType(StrEnum):
    """列策略类型：hidden 不进 Scan 与模型上下文；masked 脱敏后返回。"""

    HIDDEN = "hidden"
    MASKED = "masked"


class MaskRule(StrEnum):
    """列脱敏规则：NONE 表示不脱敏（hidden 策略固定为 NONE）。"""

    NONE = ""
    HASH = "hash"
    TRUNCATE = "truncate"
    NULL = "null"


SUBJECT_TYPES = frozenset(SubjectType)
SCOPE_TYPES = frozenset(ScopeType)
POLICY_TYPES = frozenset(PolicyType)
MASK_RULES = frozenset(MaskRule)
