"""权限子包：RowScope 契约、实时解析（user_id → 业务角色 → 数据范围）与列策略消费。

业务角色来自 semantic.biz_role（0014），不走 JWT / platform.user_role；
0018 起数据范围按数据源隔离；B3 编译入口通过 resolver.resolve_permissions 一次解析全部参与表。
"""

from codegenx.ai_service.metric_query.permission.column_policy import (
    ColumnKey,
    ColumnPolicyResolution,
    column_key,
)
from codegenx.ai_service.metric_query.permission.resolver import PermissionResolution, resolve_permissions
from codegenx.ai_service.metric_query.permission.row_scope import (
    RowScope,
    RowScopePlan,
    RowScopeResolution,
    resolve_row_scope,
)

__all__ = [
    "ColumnKey",
    "ColumnPolicyResolution",
    "PermissionResolution",
    "RowScope",
    "RowScopePlan",
    "RowScopeResolution",
    "column_key",
    "resolve_permissions",
    "resolve_row_scope",
]
