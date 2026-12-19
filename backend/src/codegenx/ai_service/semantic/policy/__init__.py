"""权限子包：业务角色、数据范围、行/列策略的配置维护与运行期解析。

0014 起业务角色独立于 semantic.biz_role，与 platform 系统角色分治；
数据权限主体来自 biz_role.id，平台身份与功能权限仍归 platform.role / user_role。

管理端：biz_role_service / policy_service（配置 CRUD）。
运行期：permission_service.resolve_permissions（user_id → 权限环境），
由查询层门禁统一调用；column_policy / row_scope 为解析产物的数据结构。
"""

from codegenx.ai_service.semantic.policy import (
    biz_role_service,
    column_policy,
    permission_service,
    policy_service,
    row_scope,
)
from codegenx.ai_service.semantic.policy.column_policy import (
    ColumnKey,
    ColumnPolicyResolution,
    column_key,
)
from codegenx.ai_service.semantic.policy.permission_service import (
    PermissionResolution,
    resolve_permissions,
    schema_whitelist,
)
from codegenx.ai_service.semantic.policy.row_scope import (
    RowScope,
    RowScopePlan,
    RowScopeResolution,
    resolve_row_scope,
)

__all__ = [
    "biz_role_service",
    "column_policy",
    "permission_service",
    "policy_service",
    "row_scope",
    "ColumnKey",
    "ColumnPolicyResolution",
    "PermissionResolution",
    "RowScope",
    "RowScopePlan",
    "RowScopeResolution",
    "column_key",
    "resolve_permissions",
    "resolve_row_scope",
    "schema_whitelist",
]
