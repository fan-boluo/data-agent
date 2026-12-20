"""T1 权限闸：契约 IR 必须含 row_scope 节点覆盖全部 required 策略表（fail-closed）。

节点由 RowScopeFilter.to_dict 产出，兼容扁平 schema/table 形态；
节点只允许指向本次参与表，缺失或越界即视为编译器缺陷。
"""

from __future__ import annotations

from typing import Any

from codegenx.ai_service.metric_query.gate.audit.types import GateVerdict


def _scope_node_tables(nodes: list[dict[str, Any]]) -> set[str]:
    """row_scope 节点 → 规范化表键（schema.table）。

    节点由 RowScopeFilter.to_dict 产出（物理列嵌套在 column 内），同时兼容
    顶层 schema/table 的扁平形态，便于手工构造的契约也能被一致校验。
    """
    tables: set[str] = set()
    for node in nodes:
        if not isinstance(node, dict):
            continue
        column = node.get("column") if isinstance(node.get("column"), dict) else {}
        schema = str(column.get("schema") or node.get("schema") or "").strip()
        table = str(column.get("table") or node.get("table") or "").strip()
        if table:
            tables.add(f"{schema}.{table}" if schema else table)
    return tables


def gate_t1(contract: dict[str, Any], permission: Any) -> GateVerdict:
    """IR 必含 row_scope 节点且覆盖全部 required 策略表（fail-closed）。

    权限环境（PermissionResolution.row_scope.required_tables）由执行前实时
    解析提供；编译期自检时注入的是编译期解析结果，语义一致。
    """
    violations: list[str] = []
    annotations: list[str] = []
    resolved = contract.get("resolved") if isinstance(contract, dict) else None
    resolved = resolved if isinstance(resolved, dict) else {}
    scope_nodes = list(resolved.get("row_scope") or [])
    if not scope_nodes:
        scope_nodes = list(contract.get("row_scope") or [])
    node_tables = _scope_node_tables(scope_nodes)

    contract_tables = [str(t or "").strip() for t in (resolved.get("tables") or []) if t]
    # 节点只允许指向本次参与表：指向其他表 = 编译产物不一致/被篡改
    for key in sorted(node_tables):
        if key not in contract_tables:
            violations.append(f"row_scope 节点指向非参与表: {key}")

    if permission is None:
        annotations.append("未注入权限环境，T1 仅校验节点-参与表一致性")
        return GateVerdict("T1", not violations, tuple(violations), tuple(annotations))

    plan = getattr(permission, "row_scope", None)
    required_tables = [str(t or "").strip() for t in (getattr(plan, "required_tables", ()) or []) if t]
    for key in required_tables:
        if key not in node_tables:
            violations.append(f"required 行权限表缺少 row_scope 节点: {key}")
    return GateVerdict("T1", not violations, tuple(violations), tuple(annotations))
