"""G2/G3 列解析：逻辑名→物理列收窄、角色与列权限校验。"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from codegenx.ai_service.metric_query.constants import ErrorCode
from codegenx.ai_service.metric_query.gate.common import (
    fail_gate,
    is_physical_object,
    norm,
)
from codegenx.ai_service.metric_query.gate.context import GateContext, GateReport
from codegenx.ai_service.metric_query.gate.ir import (
    ColumnRef,
)
from codegenx.ai_service.metric_query.intention.intent import QueryIntent
from codegenx.ai_service.metric_query.lookup import SemanticLookup
from codegenx.ai_service.semantic.semantic_meta import ColumnCard, MetricCard


@dataclass
class ColumnResolution:
    """G2/G3 列解析产物：维度/明细/过滤三组卡片 + 归一化物理列引用。"""

    detail_mode: bool
    dimension_cards: list[ColumnCard]
    field_cards: list[ColumnCard]
    filter_cards: list[ColumnCard]
    dimensions: list[ColumnRef]
    fields: list[ColumnRef]


async def _join_context_tables(
    lookup: SemanticLookup, metric_cards: list[MetricCard]
) -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    """指标上下文表（分层）：返回 (指标本表集, 一跳 verified 关联表集)。

    星型模型下同名逻辑列（如 branch_id、brand）会命中多张表；
    只有指标来源表及其直接关联表上的命中才是有效解析目标。
    """
    base_tables: set[tuple[str, str]] = set()
    table_schemas = await lookup.table_schemas()
    for card in metric_cards:
        if card.table_name:
            schema = table_schemas.get(card.table_name, "")
            base_tables.add((schema, card.table_name))
    related: set[tuple[str, str]] = set()
    for edge in await lookup.relations():
        if edge.verified is False:
            continue
        if edge.left_key in base_tables:
            related.add(edge.right_key)
        if edge.right_key in base_tables:
            related.add(edge.left_key)
    return base_tables, related


def _narrow_by_context(
    matches: list[ColumnCard],
    context: tuple[set[tuple[str, str]], set[tuple[str, str]]],
    name: str,
) -> list[ColumnCard]:
    """多表命中时按指标上下文分层收敛：先本表命中，其次一跳关联表。

    收敛后仍不唯一则原样返回（由调用方报歧义）。
    """
    if len({(c.schema, c.table) for c in matches}) <= 1:
        return matches
    base, related = context
    for tier in (base, base | related):
        if not tier:
            continue
        narrowed = [c for c in matches if (c.schema, c.table) in tier]
        if len({(c.schema, c.table, c.name) for c in narrowed}) == 1:
            return narrowed
    return matches


def check_column_access(
    cards: list[ColumnCard],
    label: str,
    report: GateReport,
    column_policy: Any,
) -> None:
    """列权限检查（纯函数，G8 权限）：hidden 列不得进入语义匹配/编译上下文。"""
    if column_policy is None:
        return
    hidden = getattr(column_policy, "hidden", frozenset()) or frozenset()
    for card in cards:
        if (card.schema, card.table, card.name) in hidden:
            fail_gate(
                report,
                "G8",
                ErrorCode.E_PERMISSION_DENIED,
                f"{label}涉及被隐藏的列: {card.schema}.{card.table}.{card.name}",
                hint="当前业务角色无权访问该列，请更换字段或联系管理员调整列策略",
            )


def check_hidden_ref(ref: ColumnRef, label: str, report: GateReport, column_policy: Any) -> None:
    """物理列引用的隐藏检查（G8 权限；时间列等无 ColumnCard 的场景）。"""
    if column_policy is None:
        return
    hidden = getattr(column_policy, "hidden", frozenset()) or frozenset()
    if (ref.schema, ref.table, ref.column) in hidden:
        fail_gate(
            report,
            "G8",
            ErrorCode.E_PERMISSION_DENIED,
            f"{label}涉及被隐藏的列: {ref.schema}.{ref.table}.{ref.column}",
            hint="当前业务角色无权访问该列",
        )


async def _resolve_single_column(
    lookup: SemanticLookup,
    name: str,
    join_context: tuple[set[tuple[str, str]], set[tuple[str, str]]],
    report: GateReport,
    *,
    label: str,
    candidates_fn: Callable[[], Awaitable[list[str]]],
    hint_empty: str = "",
    hint_table: str = "",
    check_physical: bool = True,
) -> ColumnCard:
    """单列解析公共路径（G2 三段校验）：登记命中 → 唯一性 → 所属表审核。"""
    matches = _narrow_by_context(await lookup.match_columns(name), join_context, name)
    if not matches:
        if check_physical and await is_physical_object(lookup, name):
            fail_gate(report, "G2", ErrorCode.E_UNSAFE_SQL, f"intent 携带物理对象名: {name}")
        fail_gate(
            report,
            "G2",
            ErrorCode.E_DIM_AMBIGUOUS,
            f"语义层未登记{label}: {name}",
            candidates=(await candidates_fn())[:30],
            hint=hint_empty,
        )
    distinct = {(c.schema, c.table, c.name) for c in matches}
    if len(distinct) > 1:
        fail_gate(
            report,
            "G2",
            ErrorCode.E_DIM_AMBIGUOUS,
            f"{label}不唯一: {name}",
            candidates=[f"{c.schema}.{c.table}.{c.name}" for c in matches],
            hint="请补充限定名或收敛语义层同义词",
        )
    card = matches[0]
    if card.table_status != "verified":
        fail_gate(
            report,
            "G2",
            ErrorCode.E_DIM_AMBIGUOUS,
            f"{label}所属表未审核: {card.schema}.{card.table}",
            candidates=[f"{card.schema}.{card.table}.{card.name}"],
            hint=hint_table,
        )
    return card


async def resolve_query_columns(
    intent: QueryIntent,
    lookup: SemanticLookup,
    ctx: GateContext,
    report: GateReport,
    metric_cards: list[MetricCard],
    detail_mode: bool,
) -> ColumnResolution:
    """G2 维度/明细/过滤列解析 + G3 角色匹配 + 列权限预检。"""
    join_context = await _join_context_tables(lookup, metric_cards)

    dimension_cards: list[ColumnCard] = []
    for name in dict.fromkeys(intent.dimensions):
        card = await _resolve_single_column(
            lookup,
            name,
            join_context,
            report,
            label="维度",
            candidates_fn=lambda: lookup.column_names("dimension"),
            hint_empty="只能使用已登记维度",
            hint_table="请先完成表级 verified 审核",
        )
        if metric_cards:
            # 维度必须落在指标声明的可用维度内（禁止任意维度下钻）
            allowed = {norm(item) for m in metric_cards for item in m.dimensions}
            if not ({norm(name), norm(card.name)} & allowed):
                fail_gate(
                    report,
                    "G2",
                    ErrorCode.E_DIM_AMBIGUOUS,
                    f"维度不在指标可用维度内: {name}",
                    candidates=sorted(allowed)[:30] or None,
                    hint="请在语义层把该维度加入指标 dimensions，或更换维度",
                )
        check_column_access([card], f"分组维度 {name}", report, ctx.column_policy)
        dimension_cards.append(card)

    # 明细列：命中且表 verified 即可；角色保持宽松（measure/time/key 均可输出）
    field_cards: list[ColumnCard] = []
    if detail_mode:
        for name in dict.fromkeys(intent.fields):
            card = await _resolve_single_column(
                lookup,
                name,
                join_context,
                report,
                label="明细字段",
                candidates_fn=lambda: lookup.column_names(),
                hint_empty="只能使用已登记列的逻辑名",
                hint_table="请先完成表级 verified 审核",
            )
            check_column_access([card], f"明细字段 {name}", report, ctx.column_policy)
            field_cards.append(card)

    filter_cards: list[ColumnCard] = []
    for spec in intent.filters:
        card = await _resolve_single_column(
            lookup,
            spec.field,
            join_context,
            report,
            label="过滤字段",
            candidates_fn=lambda: lookup.column_names(),
            check_physical=False,
        )
        check_column_access([card], f"过滤字段 {spec.field}", report, ctx.column_policy)
        filter_cards.append(card)
    report.add("G2", True)

    # ── G3 角色匹配 ───────────────────────────────────────
    for name, card in zip(dict.fromkeys(intent.dimensions), dimension_cards, strict=False):
        if card.role != "dimension":
            fail_gate(
                report,
                "G3",
                ErrorCode.E_ROLE_MISMATCH,
                f"{name} 的列角色为 {card.role}，不能作为分组维度",
                hint="分组维度必须在语义层标注 role=dimension",
            )
    for spec, card in zip(intent.filters, filter_cards, strict=False):
        if card.role == "measure":
            fail_gate(
                report,
                "G3",
                ErrorCode.E_ROLE_MISMATCH,
                f"度量列不能直接过滤: {spec.field}",
                hint="请把度量条件表达为指标，或改用维度/键列过滤",
            )
    report.add("G3", True)

    # 归一化选中列：维度与明细列（明细列仅在 detail 分支解析）
    dimensions = [
        ColumnRef(
            schema=card.schema,
            table=card.table,
            column=card.name,
            data_type=card.data_type,
            role=card.role,
            logical=name,
        )
        for name, card in zip(dict.fromkeys(intent.dimensions), dimension_cards, strict=False)
    ]
    fields = [
        ColumnRef(
            schema=card.schema,
            table=card.table,
            column=card.name,
            data_type=card.data_type,
            role=card.role,
            logical=name,
        )
        for name, card in zip(dict.fromkeys(intent.fields), field_cards, strict=False)
    ]
    return ColumnResolution(
        detail_mode=detail_mode,
        dimension_cards=dimension_cards,
        field_cards=field_cards,
        filter_cards=filter_cards,
        dimensions=dimensions,
        fields=fields,
    )
