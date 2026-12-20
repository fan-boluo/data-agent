"""T3 白名单闸：AST 提取 SQL 实际引用的表/列，与语义层登记白名单比对。

入参 whitelist 为 SemanticLookup.query_whitelist() 产出的 QueryWhitelist；
为 None 时跳过（内部链路未提供白名单，显式降级留痕）。

白名单来源 = 语义层登记列 + 关系边两侧表；编译器输出别名单独放行。
"""

from __future__ import annotations

from typing import Any

from codegenx.ai_service.metric_query.gate.audit.types import GateVerdict
from codegenx.ai_service.semantic.semantic_meta import QueryWhitelist

try:
    import sqlglot
    from sqlglot import exp

    _SQLGLOT_AVAILABLE = True
except ImportError:  # pragma: no cover
    sqlglot = None  # type: ignore[assignment]
    exp = None  # type: ignore[assignment]
    _SQLGLOT_AVAILABLE = False


def _compiler_aliases(resolved: dict[str, Any]) -> set[str]:
    """编译器生成的输出别名（与 compiler.compile_query 的 mN/dN/fN 生成规则一致）。"""
    aliases = {"period", "q"}  # compare 分支常量列与 UNION 外层别名
    aliases |= {f"m{i}" for i in range(len(resolved.get("metrics") or []))}
    # 粒度列会占用 d{len(dimensions)}，故多留一位
    aliases |= {f"d{i}" for i in range(len(resolved.get("dimensions") or []) + 1)}
    if resolved.get("detail"):
        aliases |= {f"f{i}" for i in range(len(resolved.get("fields") or []))}
    return {a.lower() for a in aliases}


def gate_t3(sql: str, contract: dict[str, Any], whitelist: QueryWhitelist | None) -> GateVerdict:
    """AST 提取 SQL 实际引用的表/列，与语义层登记白名单比对。

    白名单来源 = 语义层登记列（跨指标卡/维度/过滤的统一权威）+
    关系边两侧表；别名（m0/d0/f0/period/q）按编译器生成规则放行。
    """
    violations: list[str] = []
    if whitelist is None:
        return GateVerdict("T3", True, (), ("未提供语义层白名单，白名单闸跳过（内部链路）",))
    if not _SQLGLOT_AVAILABLE:
        return GateVerdict("T3", True, (), ("AST 校验不可用（sqlglot 未安装），白名单闸跳过",))

    text = str(sql or "")
    try:
        statements = sqlglot.parse(text, dialect="postgres")
    except Exception as exc:  # noqa: BLE001 - T2 已报解析失败，这里不重复判
        return GateVerdict("T3", True, (), (f"SQL 无法解析，白名单闸跳过（由 T2 拒绝）: {type(exc).__name__}",))
    if len(statements) != 1 or statements[0] is None:
        return GateVerdict("T3", True, (), ("SQL 非单条语句，白名单闸跳过（由 T2 拒绝）",))
    statement = statements[0]

    resolved = contract.get("resolved") if isinstance(contract, dict) else {}
    resolved = resolved if isinstance(resolved, dict) else {}
    aliases = _compiler_aliases(resolved)

    # 语义层登记白名单（QueryWhitelist，坐标与列名已小写化）
    allowed_tables = set(getattr(whitelist, "tables", ()) or ())
    allowed_table_names = set(getattr(whitelist, "table_names", ()) or ())
    allowed_columns = set(getattr(whitelist, "columns", ()) or ())

    # AST 实际引用
    sql_tables: set[tuple[str, str]] = set()
    for table in statement.find_all(exp.Table):
        schema = (table.db or "").strip().strip('"').lower()
        name = (table.name or "").strip().strip('"').lower()
        if not name:
            continue
        if schema:
            sql_tables.add((schema, name))
        else:
            # 未限定 schema：按表名匹配（契约 SQL 应全限定，出现未限定即收紧检查）
            if name not in allowed_table_names:
                violations.append(f"引用未登记表: {name}")
    for schema, name in sorted(sql_tables):
        if (schema, name) not in allowed_tables:
            violations.append(f"引用未登记表: {schema}.{name}")

    sql_table_names = {name for _, name in sql_tables}
    for column in statement.find_all(exp.Column):
        name = (column.name or "").strip().strip('"').lower()
        if not name:
            continue
        if name in aliases or name in allowed_columns:
            # 输出别名或已登记列
            qualifier = (column.table or "").strip().strip('"').lower()
            if qualifier and qualifier not in sql_table_names and qualifier not in aliases:
                violations.append(f"列限定符指向未引用表: {qualifier}.{name}")
            continue
        violations.append(f"引用未登记列: {name}")

    return GateVerdict("T3", not violations, tuple(violations), ())
