"""G9/G11 输出形态门禁：注入扫描与 limit 收敛、HAVING 与排序自检。

（编号对齐《问数设计.md》§6：G9 安全、G11 编译自检；G1 完整性只在
QueryIntent.check_completeness 一处实现。）
"""

from __future__ import annotations

from codegenx.ai_service.metric_query.constants import ErrorCode
from codegenx.ai_service.metric_query.gate.column import (
    ColumnResolution,
)
from codegenx.ai_service.metric_query.gate.common import (
    fail_gate,
)
from codegenx.ai_service.metric_query.gate.context import GateContext, GateReport
from codegenx.ai_service.metric_query.gate.ir import (
    ResolvedHaving,
    ResolvedMetric,
    ResolvedOrder,
)
from codegenx.ai_service.metric_query.intention.intent import QueryIntent
from codegenx.ai_service.semantic.semantic_meta import ColumnCard


def resolve_security_limit(
    intent: QueryIntent,
    ctx: GateContext,
    report: GateReport,
    notes: list[str],
) -> int:
    """G9 安全：注入扫描（纵深防御）+ limit 默认值与上限收敛。"""
    intent.reject_unsafe_literals()
    limit = int(intent.limit or ctx.default_limit)
    if limit <= 0:
        limit = ctx.default_limit
    if limit > ctx.max_limit:
        limit = ctx.max_limit
        notes.append(f"limit 超过上限，已收敛为 {ctx.max_limit}")
    report.add("G9", True)
    return limit


def resolve_havings(
    intent: QueryIntent,
    metrics: list[ResolvedMetric],
    detail_mode: bool,
    report: GateReport,
    notes: list[str],
) -> list[ResolvedHaving]:
    """G11 HAVING 受限模板：只允许对本次查询已声明指标的聚合结果做阈值比较。

    op/值类型已在 intent 层白名单校验。
    """
    havings: list[ResolvedHaving] = []
    metric_names = {m.name for m in metrics}
    for spec in intent.having:
        if detail_mode:
            fail_gate(report, "G11", ErrorCode.E_COMPILE_FAILED, "明细查询不支持 HAVING（无聚合结果）")
        if spec.metric not in metric_names:
            fail_gate(
                report,
                "G11",
                ErrorCode.E_COMPILE_FAILED,
                f"HAVING 指标不在查询指标中: {spec.metric}",
                candidates=sorted(metric_names)[:20],
                hint="HAVING 只能对本次查询已声明的指标做阈值比较",
            )
        havings.append(ResolvedHaving(metric=spec.metric, op=spec.op, value=float(spec.value)))
    if havings:
        notes.append("HAVING 阈值过滤：" + "、".join(f"{h.metric} {h.op} {h.value:g}" for h in havings))
    report.add("G11", True)
    return havings


def resolve_output_orders(
    intent: QueryIntent,
    metrics: list[ResolvedMetric],
    resolution: ColumnResolution,
    grain: str,
    time_column: ColumnCard | None,
    report: GateReport,
) -> list[ResolvedOrder]:
    """G11 编译自检：输出列重名检查 + 排序字段合法性。"""
    output_names = [m.name for m in metrics] + [d.logical for d in resolution.dimensions]
    if resolution.detail_mode:
        output_names += [f.logical for f in resolution.fields]
    if len(set(output_names)) != len(output_names):
        fail_gate(report, "G11", ErrorCode.E_COMPILE_FAILED, "输出列存在重名")
    # 时间粒度维也可参与排序（别名由编译器生成）
    if grain and time_column is not None and time_column.name not in output_names:
        output_names.append(time_column.name)
    orders: list[ResolvedOrder] = []
    for order in intent.order:
        if order.field not in output_names:
            fail_gate(
                report,
                "G11",
                ErrorCode.E_COMPILE_FAILED,
                f"排序字段不在输出列: {order.field}",
                candidates=output_names,
            )
        orders.append(ResolvedOrder(field=order.field, dir=order.dir))
    report.add("G11", True)
    return orders
