"""G8 权限门禁：行权限 IR 注入与覆盖校验、列策略。

（原 G7 编号已对齐《问数设计.md》§6：G8 权限。数据源/schema 授权白名单段
已删除——数据源唯一来源会话 current_ds，与编译入口同源，重复校验恒真。）
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from codegenx.ai_service.metric_query.constants import ErrorCode, QAError
from codegenx.ai_service.metric_query.gate.common import (
    fail_gate,
    norm,
    table_key,
)
from codegenx.ai_service.metric_query.gate.context import GateContext, GateReport
from codegenx.ai_service.metric_query.gate.ir import (
    ColumnRef,
    RowScopeFilter,
)
from codegenx.ai_service.metric_query.lookup import SemanticLookup


@dataclass
class PermissionOutcome:
    """G8 权限注入产物：行权限 IR 节点与列策略/版本（进契约指纹）。"""

    row_scope_filters: list[RowScopeFilter]
    column_policy_dict: dict[str, Any]
    permission_version: str


async def build_row_scope_filters(plan: Any, lookup: SemanticLookup, tables: list[str]) -> list[RowScopeFilter]:
    """行权限计划 → IR Filter 节点（纯函数，fail-closed）。

    - 只处理本次查询实际参与的表；scope_field 必须解析到该表已登记的物理列，
      否则拒绝编译（注册期校验的运行期兜底，T1 闸）。
    - 值集合为空的 required 策略直接拒绝；非 required 的空集合跳过。
    - 返回顺序稳定，保证同输入指纹一致。
    """
    if plan is None:
        return []
    scopes = list(getattr(plan, "scopes", ()) or ())
    required_tables = set(getattr(plan, "required_tables", ()) or ())
    participating = {str(t).strip().lower() for t in tables}

    filters: list[RowScopeFilter] = []
    for scope in scopes:
        key = table_key(getattr(scope, "schema", ""), getattr(scope, "table", ""))
        if key.lower() not in participating:
            continue
        values = tuple(str(v) for v in (getattr(scope, "scope_values", None) or []) if str(v))
        if not values:
            if key in required_tables:
                raise QAError(
                    ErrorCode.E_PERMISSION_DENIED,
                    f"表 {key} 要求行权限但范围为空（维度 {getattr(scope, 'scope_dim', '')}）",
                    hint="请为当前业务角色配置数据范围",
                    retryable=False,
                )
            continue
        # 按字段名定向取列卡，再按权限计划声明的物理坐标精确收敛（不走全量列快照）
        scope_field = str(getattr(scope, "scope_field", "") or "")
        matches = [
            c
            for c in await lookup.match_columns(scope_field)
            if norm(c.schema) == norm(getattr(scope, "schema", ""))
            and norm(c.table) == norm(getattr(scope, "table", ""))
            and norm(c.name) == norm(scope_field)
        ]
        if not matches:
            raise QAError(
                ErrorCode.E_PERMISSION_DENIED,
                f"表 {key} 的行权限字段未登记: {getattr(scope, 'scope_field', '')}",
                hint="请在语义层采集并标注该物理列后重试",
                retryable=False,
            )
        card = matches[0]
        filters.append(
            RowScopeFilter(
                column=ColumnRef(
                    schema=card.schema,
                    table=card.table,
                    column=card.name,
                    data_type=card.data_type,
                    role=card.role,
                    logical=getattr(scope, "scope_dim", ""),
                ),
                values=values,
                scope_dim=str(getattr(scope, "scope_dim", "") or ""),
                required=key in required_tables,
            )
        )
    return sorted(
        filters,
        key=lambda f: (
            f.column.schema,
            f.column.table,
            f.column.column,
            f.values,
        ),
    )


def check_row_scope_coverage(report: GateReport, plan: Any, filters: list[RowScopeFilter]) -> None:
    """T1 权限闸：required 策略表必须有 row_scope 节点，缺则 fail-closed。"""
    if plan is None:
        return
    covered = {table_key(f.column.schema, f.column.table) for f in filters}
    for key in getattr(plan, "required_tables", ()) or ():
        if str(key) not in covered:
            fail_gate(
                report,
                "G8",
                ErrorCode.E_PERMISSION_DENIED,
                f"表 {key} 要求行权限，但编译产物缺少 row_scope 节点",
                hint="编译器缺陷：拒绝执行，请检查权限解析与 JOIN 表覆盖",
            )


async def check_permission_gate(
    ctx: GateContext,
    lookup: SemanticLookup,
    report: GateReport,
    tables: list[str],
) -> PermissionOutcome:
    """G8 权限：行权限 IR 节点构建与覆盖校验（fail-closed）。"""
    row_scope_filters = await build_row_scope_filters(ctx.row_scope, lookup, tables)
    check_row_scope_coverage(report, ctx.row_scope, row_scope_filters)
    column_policy_dict = ctx.column_policy.to_dict() if ctx.column_policy is not None else {}
    permission_version = str(
        getattr(ctx, "permission_version", "")
        or getattr(ctx.row_scope, "permission_version", "")
        or getattr(ctx.column_policy, "permission_version", "")
        or ""
    )
    report.add(
        "G8",
        True,
        message=(
            f"行权限节点 {len(row_scope_filters)} 条"
            f"（表 {len(tables)}）/ 列策略 hidden {len(getattr(ctx.column_policy, 'hidden', ()) or ())} "
            f"masked {len(getattr(ctx.column_policy, 'masked', {}) or {})}"
            if ctx.column_policy is not None
            else "行级过滤未注入（无权限环境）"
        ),
    )
    return PermissionOutcome(
        row_scope_filters=row_scope_filters,
        column_policy_dict=column_policy_dict,
        permission_version=permission_version,
    )
