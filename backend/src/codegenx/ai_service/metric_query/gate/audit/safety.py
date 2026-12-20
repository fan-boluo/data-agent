"""T2 安全闸：正则初筛 + sqlglot AST 终判，仅单条只读 SELECT，无危险元素。"""

from __future__ import annotations

import re
from typing import Any

from codegenx.ai_service.metric_query.gate.audit.types import GateVerdict
from codegenx.ai_service.utils.dbutils import check_sql_safety

try:
    import sqlglot
    from sqlglot import exp

    _SQLGLOT_AVAILABLE = True
except ImportError:  # pragma: no cover
    sqlglot = None  # type: ignore[assignment]
    exp = None  # type: ignore[assignment]
    _SQLGLOT_AVAILABLE = False

_MULTI_STMT_TOKENS = (";", "--", "/*", "*/")

_FORBIDDEN_FUNC = re.compile(
    r"^(pg_sleep|pg_sleep_for|pg_sleep_until|pg_read_file|pg_read_binary_file|pg_ls_dir"
    r"|pg_terminate_backend|pg_cancel_backend|pg_reload_conf|pg_rotate_logfile"
    r"|pg_advisory_\w+|lo_import|lo_export|lo_get|lo_put|lo_create|lo_unlink"
    r"|dblink\w*|setval|nextval|copy_from|pg_backup_\w+|pg_create_\w+|pg_drop_\w+)$",
    re.IGNORECASE,
)

_SYSTEM_SCHEMAS = {"pg_catalog", "information_schema"}


def _function_name(func: Any) -> str:
    """取函数名（小写）；Anonymous 函数名在 func.this，其余走 sql_name。"""
    this = getattr(func, "this", None)
    if type(func).__name__ == "Anonymous":
        if isinstance(this, str):
            return this.lower()
        return str(getattr(this, "name", "") or "").lower()
    try:
        return func.sql_name().lower()
    except Exception:  # noqa: BLE001 - 取名失败按未知处理
        return ""


def _forbidden_statement_types() -> tuple[type, ...]:
    """按 sqlglot 版本可用性收集禁用的语句节点类型（缺失类自动跳过）。"""
    if not _SQLGLOT_AVAILABLE:
        return ()
    candidates = (
        "Insert",
        "Update",
        "Delete",
        "Merge",
        "Drop",
        "Alter",
        "Create",
        "TruncateTable",
        "Grant",
        "Command",
        "Copy",
        "Set",
        "Transaction",
        "Commit",
        "Rollback",
        "Use",
        "Analyze",
        "Declare",
        "Export",
    )
    return tuple(cls for name in candidates if (cls := getattr(exp, name, None)) is not None)


def gate_t2(sql: str, params: list[Any]) -> GateVerdict:
    """正则初筛 + sqlglot AST 终判：仅单条只读 SELECT，无危险元素。"""
    violations: list[str] = []
    annotations: list[str] = []
    text = str(sql or "")

    # 初筛一：只读前缀 + 禁止写关键字（executor 同款规则）
    try:
        check_sql_safety(text)
    except ValueError as exc:
        violations.append(f"正则初筛: {exc}")

    # 初筛二：多语句/注释特征
    body = text.strip().rstrip(";")
    if any(token in body for token in _MULTI_STMT_TOKENS):
        violations.append("SQL 含多语句或注释特征")

    if not _SQLGLOT_AVAILABLE:
        # sqlglot 缺失：正则初筛作为唯一防线，显式标注（不静默放行）
        annotations.append("AST 校验不可用（sqlglot 未安装），仅正则初筛放行")
        return GateVerdict("T2", not violations, tuple(violations), tuple(annotations))

    try:
        statements = sqlglot.parse(text, dialect="postgres")
    except Exception as exc:  # noqa: BLE001 - 解析失败一律拒绝（fail-closed）
        violations.append(f"AST 解析失败: {type(exc).__name__}: {exc}")
        return GateVerdict("T2", False, tuple(violations), ())

    if len(statements) != 1 or statements[0] is None:
        violations.append(f"SQL 必须是单条语句，实际 {len(statements)} 条")
        return GateVerdict("T2", False, tuple(violations), ())

    statement = statements[0]
    # 顶层必须是 SELECT / UNION（compare 分支渲染为 UNION ALL 复合查询）
    if not isinstance(statement, (exp.Select, exp.Union)):
        violations.append(f"顶层语句必须是 SELECT，实际为 {type(statement).__name__}")

    # AST 全树扫描：禁用语句类型（嵌套写操作/DDL/事务等）
    for node in statement.walk():
        if isinstance(node, _forbidden_statement_types()):
            violations.append(f"包含禁用语句节点: {type(node).__name__}")
            break

    # 危险函数（Anonymous 函数的真名在 func.this，如 pg_sleep/lo_import）
    for func in statement.find_all(exp.Func):
        name = _function_name(func)
        if name and _FORBIDDEN_FUNC.match(name):
            violations.append(f"包含危险函数: {name}")

    # 系统表 / 系统 schema
    for table in statement.find_all(exp.Table):
        db = (table.db or "").strip().strip('"').lower()
        if db in _SYSTEM_SCHEMAS:
            violations.append(f"引用系统 schema: {db}.{table.name}")

    # 参数占位符一致性：$1..$n 必须连续且与参数数量一致（防篡改/错位）
    placeholder_numbers: list[int] = []
    for p in statement.find_all(exp.Parameter):
        raw = getattr(p.this, "this", None)
        try:
            placeholder_numbers.append(int(str(raw)))
        except (TypeError, ValueError):
            continue
    placeholder_numbers = sorted(set(placeholder_numbers))
    if placeholder_numbers and placeholder_numbers != list(range(1, len(params) + 1)):
        violations.append(f"参数占位符 {placeholder_numbers} 与参数数量 {len(params)} 不一致")

    return GateVerdict("T2", not violations, tuple(violations), tuple(annotations))
