"""行级权限子包：RowScope 契约与实时解析（user_id → 业务角色 → 数据范围）。

业务角色来自 semantic.biz_role（0014），不走 JWT / platform.user_role。
"""

from codegenx.ai_service.metric_query.permission.row_scope import (
    RowScope,
    RowScopeResolution,
    resolve_row_scope,
)

__all__ = ["RowScope", "RowScopeResolution", "resolve_row_scope"]
