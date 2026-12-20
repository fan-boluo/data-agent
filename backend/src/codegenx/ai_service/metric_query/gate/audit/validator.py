"""审计三道闸：编译后自检与执行前复核共用的契约产物校验。

T1 权限闸 → T2 安全闸 → T3 白名单闸；任一失败即抛 QAError。
各闸实现拆在同目录独立模块；本文件只负责编排与失败汇总。
"""

from __future__ import annotations

from typing import Any

from codegenx.ai_service.metric_query.constants import ErrorCode, QAError
from codegenx.ai_service.metric_query.gate.audit import permission as perm_gate
from codegenx.ai_service.metric_query.gate.audit import safety as safety_gate
from codegenx.ai_service.metric_query.gate.audit import whitelist as allowlist_gate
from codegenx.ai_service.metric_query.gate.audit.types import GatekeeperReport


def audit_contract(
    sql: str,
    params: list[Any],
    contract: dict[str, Any],
    *,
    permission: Any = None,
    whitelist: Any = None,
) -> GatekeeperReport:
    """统一校验入口：T1 权限闸 → T2 安全闸 → T3 白名单闸。

    Args:
        sql: 渲染后的契约 SQL。
        params: 与 SQL 占位符对应的绑定参数。
        contract: 编译契约（含 resolved/row_scope）。
        whitelist: 语义层白名单（QueryWhitelist）；为 None 时 T3 跳过并留痕。
        permission: 当前权限环境（PermissionResolution）；为 None 时 T1 只做
            节点-参与表一致性校验，不做 required 覆盖检查。

    Returns:
        GatekeeperReport；任何一道闸失败即抛 QAError。
    """
    report = GatekeeperReport(
        verdicts=(
            perm_gate.gate_t1(contract, permission),
            safety_gate.gate_t2(sql, params),
            allowlist_gate.gate_t3(sql, contract, whitelist),
        )
    )
    if not report.ok:
        for verdict in report.verdicts:
            if verdict.ok:
                continue
            code = ErrorCode.E_UNSAFE_SQL if verdict.gate == "T2" else ErrorCode.E_PERMISSION_DENIED
            raise QAError(
                code,
                f"{verdict.gate} 闸拒绝: {'；'.join(verdict.violations[:3])}",
                hint="契约产物不可执行，请重新编译；若反复出现请联系管理员（可能为编译器缺陷）",
                retryable=False,
            )
    return report
