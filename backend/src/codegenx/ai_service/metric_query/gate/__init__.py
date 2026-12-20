"""门禁子包：解析门禁（G1–G11，产出 ResolvedQuery）与审计三道闸（T1–T3）。

- resolve.run_gates / resolve.resolve_query：QueryIntent → ResolvedQuery（带校验的解析）；
- audit.audit_contract：渲染后 SQL + 契约的三道闸自检（编译后、执行前复用）。

各门禁按职责拆在同目录独立模块；本包是调用方的唯一入口。
"""

from codegenx.ai_service.metric_query.gate.audit import audit_contract
from codegenx.ai_service.metric_query.gate.audit.types import GatekeeperReport, GateVerdict
from codegenx.ai_service.metric_query.gate.context import GateContext, GateReport, GateResult, QueryResolution
from codegenx.ai_service.metric_query.gate.resolve import resolve_query, run_gates

__all__ = [
    "run_gates",
    "resolve_query",
    "audit_contract",
    "GateContext",
    "GateReport",
    "GateResult",
    "QueryResolution",
    "GateVerdict",
    "GatekeeperReport",
]
