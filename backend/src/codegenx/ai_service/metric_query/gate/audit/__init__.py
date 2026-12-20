"""审计三道闸子包（T1 权限 / T2 安全 / T3 白名单）。"""

from codegenx.ai_service.metric_query.gate.audit.validator import audit_contract

__all__ = ["audit_contract"]
