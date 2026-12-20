"""口径一致性门禁：同环比派生口径一致、版本生效日路由。"""

from __future__ import annotations

from collections import defaultdict

from codegenx.ai_service.metric_query.constants import ErrorCode
from codegenx.ai_service.metric_query.contract import formula
from codegenx.ai_service.metric_query.gate.common import (
    fail_gate,
    norm,
)
from codegenx.ai_service.metric_query.gate.context import GateReport
from codegenx.ai_service.metric_query.gate.ir import (
    CaliberCheck,
    ResolvedMetric,
    ResolvedTime,
)
from codegenx.ai_service.metric_query.intention.intent import QueryIntent
from codegenx.ai_service.semantic.semantic_meta import MetricCard


def check_caliber_consistency(metrics: list[ResolvedMetric], compare: str = "") -> CaliberCheck:
    """G7 口径一致性判定（纯函数）。

    口径版本以 semantic_binding 为准（语义层设计 §6：指标定义哈希）。
    规则：
      1. compare 查询要求每个参与指标都锁定版本（binding 非空）——两期必须同版本，
         未锁定则无法保证可比性 → 冲突。
      2. 多个指标出现"同口径不同版本"：expression 等价但 binding 不同 → 冲突
         （同一计算口径混用两个定义版本，结果不可比）。
      3. 版本锁定映射始终产出，供契约指纹/审计回显；
         无 binding 的普通查询不阻断（向后兼容），仅 lock 中该值为空。

    设计说明：真正的"分子分母同版本/去重键"检查依赖 B4 formula 公式树，
    当前 formula 未接入编译链，本函数用 semantic_binding + expression 做可执行的前置一致性校验。
    """
    conflicts: list[str] = []
    lock: dict[str, str] = {}
    by_expression: dict[str, list[str]] = defaultdict(list)

    for metric in metrics:
        name = metric.name or "?"
        binding = str(metric.semantic_binding or "").strip()
        lock[name] = binding
        # 分组键 = 表达式 + 默认过滤：表达式相同但 default_filters 不同是语义不同的
        # 指标（如同为 COUNT_DISTINCT(car_id) 的"可租/已租"），并非同一口径混版本；
        # 仅表达式与过滤全部等价而 binding 不同，才是真混版本 → 冲突
        expr_key = norm(metric.expression or "")
        filter_key = norm(metric.default_filters or "")
        if expr_key:
            by_expression[(expr_key, filter_key)].append(name)

        if compare and not binding:
            conflicts.append(f"同环比查询的指标未锁定口径版本: {name}")

    # 同 expression 但 binding 不同 → 同口径混用多版本
    for _expr, names in by_expression.items():
        if len(names) < 2:
            continue
        distinct_bindings = {lock.get(n, "") for n in names}
        if "" in distinct_bindings:
            continue  # 有未锁定的普通查询，交由 compare 规则或审计处理，不误伤
        if len(distinct_bindings) > 1:
            conflicts.append(f"同一计算口径混用多个版本，不可比: {', '.join(sorted(names))}")

    return CaliberCheck(conflicts=tuple(dict.fromkeys(conflicts)), lock=lock)


def check_caliber_routing(
    metric_cards: list[MetricCard],
    resolved_time: ResolvedTime | None,
    report: GateReport,
) -> list[str]:
    """B4 版本路由：effective_from 口径生效日跨区间检查；通过时返回审计说明。

    区间早于生效日 / 跨越变更日 → 拒绝（旧口径未登记，禁止用当前版本回溯算历史）；
    区间整体在生效日后 → 放行并留审计 note。
    """
    notes: list[str] = []
    if resolved_time is None:
        return notes
    version_conflicts = formula.check_version_routing(metric_cards, resolved_time.start, resolved_time.end)
    if version_conflicts:
        fail_gate(
            report,
            "G7",
            ErrorCode.E_CALIBER_CONFLICT,
            "；".join(version_conflicts),
            hint="请把查询拆到口径变更日前后分别执行，或在语义层登记历史口径版本",
        )
    effective_cards = [c for c in metric_cards if c.effective_from is not None]
    if effective_cards:
        notes.append(
            "口径生效日检查通过：" + "、".join(f"{c.name} 自 {c.effective_from.isoformat()}" for c in effective_cards)
        )
    return notes


def check_caliber_gate(
    intent: QueryIntent,
    metrics: list[ResolvedMetric],
    report: GateReport,
    notes: list[str],
) -> None:
    """G7 口径一致性：版本锁定 + 同环比派生指标叶子校验 + 派生公式审计说明。"""
    caliber = check_caliber_consistency(metrics, intent.compare or "")
    if not caliber.ok:
        fail_gate(
            report,
            "G7",
            ErrorCode.E_CALIBER_CONFLICT,
            "口径冲突：" + "；".join(caliber.conflicts),
            hint="请确认同环比指标均已审核并锁定版本，避免混用不同口径定义",
        )
    # B4：同环比的派生指标，分子/分母叶子必须全部锁定口径版本（分子分母级校验）
    if intent.compare:
        for metric in metrics:
            if metric.is_derived and any(not binding for binding in metric.leaf_bindings):
                fail_gate(
                    report,
                    "G7",
                    ErrorCode.E_CALIBER_CONFLICT,
                    f"同环比查询的派生指标分子/分母未全部锁定口径版本: {metric.name}",
                    hint="请确认公式叶子指标均已审核（有 semantic_binding）后重试",
                )
    for metric in metrics:
        if metric.is_derived and metric.formula_desc:
            notes.append(f"派生指标 {metric.name} = {metric.formula_desc}（公式树编译）")
