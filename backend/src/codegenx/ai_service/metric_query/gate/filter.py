"""G5 值域门禁：操作符-值个数匹配与枚举值归一。"""

from __future__ import annotations

from typing import Any

from codegenx.ai_service.metric_query.constants import ErrorCode
from codegenx.ai_service.metric_query.gate.column import (
    ColumnResolution,
)
from codegenx.ai_service.metric_query.gate.common import (
    canonical_value,
    domain_items,
    fail_gate,
)
from codegenx.ai_service.metric_query.gate.context import GateReport
from codegenx.ai_service.metric_query.gate.ir import (
    ColumnRef,
    ResolvedFilter,
)
from codegenx.ai_service.metric_query.intention.intent import QueryIntent


def resolve_filter_values(
    intent: QueryIntent,
    resolution: ColumnResolution,
    report: GateReport,
) -> tuple[list[ResolvedFilter], list[str]]:
    """G5 值域校验：操作符-值数量匹配 + value_domain 归一映射。"""
    resolved_filters: list[ResolvedFilter] = []
    notes: list[str] = []
    for spec, card in zip(intent.filters, resolution.filter_cards, strict=False):
        values = list(spec.values)
        if spec.op in ("is_null", "is_not_null"):
            if values:
                fail_gate(report, "G5", ErrorCode.E_INTENT_INCOMPLETE, f"{spec.op} 不接受 values: {spec.field}")
        elif spec.op == "between":
            if len(values) != 2:
                fail_gate(report, "G5", ErrorCode.E_INTENT_INCOMPLETE, f"between 需要 2 个值: {spec.field}")
        elif spec.op in ("in", "not_in"):
            if not values:
                fail_gate(report, "G5", ErrorCode.E_INTENT_INCOMPLETE, f"{spec.op} 至少需要 1 个值: {spec.field}")
        else:
            if len(values) != 1:
                fail_gate(report, "G5", ErrorCode.E_INTENT_INCOMPLETE, f"{spec.op} 需要且仅需 1 个值: {spec.field}")

        canonical: list[Any] = []
        for value in values:
            mapped, ok = canonical_value(value, card.value_domain)
            if not ok:
                fail_gate(
                    report,
                    "G5",
                    ErrorCode.E_VALUE_NOT_IN_DOMAIN,
                    f"过滤值不在值域内: {spec.field}={value!r}",
                    candidates=domain_items(card.value_domain)[:20],
                    hint="请从候选值中选择，或先完善语义层 value_domain",
                )
            canonical.append(mapped)
        if card.value_domain is None and spec.op not in ("is_null", "is_not_null"):
            notes.append(f"过滤字段 {spec.field} 未登记 value_domain，值未校验")
        resolved_filters.append(
            ResolvedFilter(
                column=ColumnRef(
                    schema=card.schema,
                    table=card.table,
                    column=card.name,
                    data_type=card.data_type,
                    role=card.role,
                    logical=spec.field,
                ),
                op=spec.op,
                values=canonical,
            )
        )
    report.add("G5", True)
    return resolved_filters, notes
