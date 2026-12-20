"""G2 指标解析：存在性、唯一性、审核状态与 metric_ref 一致性校验。"""

from __future__ import annotations

from typing import Any

from codegenx.ai_service.metric_query.constants import ErrorCode
from codegenx.ai_service.metric_query.contract import formula
from codegenx.ai_service.metric_query.gate.common import (
    METRIC_AGGREGATORS,
    UNSAFE_FRAGMENT,
    UNSUPPORTED_EXPR,
    WRITE_EXPR,
    fail_gate,
    is_physical_object,
    quote_identifier,
)
from codegenx.ai_service.metric_query.gate.context import GateContext, GateReport
from codegenx.ai_service.metric_query.gate.ir import (
    ColumnRef,
    ResolvedMetric,
)
from codegenx.ai_service.metric_query.intention.intent import QueryIntent
from codegenx.ai_service.metric_query.lookup import SemanticLookup
from codegenx.ai_service.semantic.semantic_meta import ColumnCard, MetricCard


async def render_metric_expression(
    raw: Any,
    lookup: SemanticLookup,
    metric_name: str,
    hidden: frozenset[tuple[str, str, str]] = frozenset(),
    prefer_tables: frozenset[tuple[str, str]] = frozenset(),
) -> str:
    """结构化度量 {field, aggregator, additive} → 受控 SQL 片段。

    字段必须解析到语义层已登记且唯一的列，聚合算子走封闭白名单，
    输出的标识符全部加引号。任何非法输入抛 ValueError（由调用方转 QAError）。
    不再接受自由 SQL 文本，杜绝表达式入口注入。hidden 为列权限隐藏坐标集合。
    prefer_tables 为指标来源表上下文：同名度量列（如 car_id 在 stock/order
    多表出现）优先解析到指标本表，仍不唯一才算歧义。
    """
    if not isinstance(raw, dict):
        raise ValueError("度量定义必须是 {field, aggregator, additive} 对象")
    field = str(raw.get("field") or "").strip()
    aggregator = str(raw.get("aggregator") or "").strip().upper()
    if not field:
        raise ValueError("度量缺少 field")
    if aggregator not in METRIC_AGGREGATORS:
        raise ValueError(f"不支持的聚合算子: {aggregator}（允许 {sorted(METRIC_AGGREGATORS)}）")

    matches = await lookup.match_columns(field)
    distinct = {(c.schema, c.table, c.name) for c in matches}
    if not distinct:
        raise ValueError(f"度量字段未登记: {field}")
    if len(distinct) > 1 and prefer_tables:
        narrowed = [c for c in matches if (c.schema, c.table) in prefer_tables]
        if len({(c.schema, c.table, c.name) for c in narrowed}) == 1:
            matches, distinct = narrowed, {(c.schema, c.table, c.name) for c in narrowed}
    if len(distinct) > 1:
        raise ValueError(f"度量字段不唯一: {field}")
    card = matches[0]
    if card.table_status != "verified":
        raise ValueError(f"度量字段所属表未审核: {card.schema}.{card.table}")
    if (card.schema, card.table, card.name) in hidden:
        raise ValueError(f"度量字段已被列权限隐藏: {card.schema}.{card.table}.{card.name}")

    column = f"{quote_identifier(card.schema)}.{quote_identifier(card.table)}.{quote_identifier(card.name)}"
    if aggregator == "COUNT_DISTINCT":
        return f"COUNT(DISTINCT {column})"
    return f"{aggregator}({column})"


async def check_metrics_registered(lookup: SemanticLookup, names: list[str]) -> list[str]:
    """指标存在性预检：返回语义层未登记的名字（保序去重）。

    工具层消歧（resolve_metrics）已在 DB 侧做存在性预检（未登记 fail-fast）；
    本函数供持有 SemanticLookup 的调用方复用同一存在性判定口径。
    编译期权威校验在 resolve_metric_cards（含唯一性/审核状态）。
    """
    missing: list[str] = []
    for name in dict.fromkeys(str(n or "").strip() for n in names):
        if name and not await lookup.match_metrics(name):
            missing.append(name)
    return missing


async def resolve_metric_cards(intent: QueryIntent, lookup: SemanticLookup, report: GateReport) -> list[MetricCard]:
    """G2 指标解析：逻辑名/synonym 精确匹配 + verified 唯一性 + 状态校验。

    指标存在性（未登记/不唯一/未审核）在此 fail-fast；本函数可独立复用。
    """
    metric_names = list(dict.fromkeys([*intent.metrics, *intent.derived]))
    metric_cards: list[MetricCard] = []
    for name in metric_names:
        matches = await lookup.match_metrics(name)
        if not matches:
            if await is_physical_object(lookup, name):
                fail_gate(
                    report,
                    "G2",
                    ErrorCode.E_UNSAFE_SQL,
                    f"intent 携带物理对象名: {name}",
                    hint="intent 只允许语义层逻辑名，禁止表名/schema 名",
                )
            fail_gate(
                report,
                "G2",
                ErrorCode.E_METRIC_AMBIGUOUS,
                f"语义层未登记指标: {name}",
                candidates=(await lookup.metric_names(verified_only=True))[:30],
                hint="只能使用已登记且已审核的指标，禁止相近替换",
            )
        if len(matches) > 1:
            verified = [m for m in matches if m.status == "verified"]
            if len(verified) != 1:
                fail_gate(
                    report,
                    "G2",
                    ErrorCode.E_METRIC_AMBIGUOUS,
                    f"指标名不唯一: {name}",
                    candidates=[m.name for m in matches],
                    hint="请从候选中选择唯一指标",
                )
            matches = verified
        card = matches[0]
        if card.status != "verified":
            fail_gate(
                report,
                "G2",
                ErrorCode.E_METRIC_AMBIGUOUS,
                f"指标未审核，不可用于契约查询: {card.name}",
                candidates=[card.name],
                hint="请先在语义层完成人工审核（status=verified）",
            )
        if card not in metric_cards:
            metric_cards.append(card)
    check_metric_refs(intent, metric_cards, report)
    return metric_cards


def check_metric_refs(intent: QueryIntent, metric_cards: list[MetricCard], report: GateReport) -> None:
    """复核 agent 回填的消歧证据（不可信输入）：id 与语义层卡片必须一致。

    证据由 resolve_metrics 工具产出、agent 回填 intent；此处独立按 name→卡片解析
    复核，声明的 id 若与真实卡片不符（幻觉/篡改/跨数据集）即 G2 fail-fast。
    证据缺省或 id=0（工具降级）时宽松放行——安全边界是 name→卡片解析本身，
    证据只提供加速与审计，绝不豁免任何门禁。
    """
    refs = list(getattr(intent, "metric_refs", ()) or ())
    if not refs:
        return
    by_name = {c.name: c for c in metric_cards}
    # 卡片也可能由 synonym 命中，name 与 ref.name 一致时直接取；否则用语义层再解析
    for ref in refs:
        rid = int(ref.id or 0)
        if rid <= 0:
            continue
        card = by_name.get(ref.name)
        if card is None:
            fail_gate(
                report,
                "G2",
                ErrorCode.E_METRIC_AMBIGUOUS,
                f"指标证据名未在查询指标中解析: {ref.name}",
                hint="metric_refs.name 必须与 metrics 中的语义层逻辑名一致",
            )
            continue
        if int(card.id) != rid:
            fail_gate(
                report,
                "G2",
                ErrorCode.E_METRIC_AMBIGUOUS,
                f"指标证据 id 与语义层不一致: {ref.name} 声明 id={rid}，实际 id={card.id}",
                hint="请重新调用 resolve_metrics 对齐指标，禁止手工编造证据",
            )


async def render_resolved_metrics(
    lookup: SemanticLookup,
    ctx: GateContext,
    report: GateReport,
    metric_cards: list[MetricCard],
    time_column: ColumnCard | None,
) -> list[ResolvedMetric]:
    """指标表达式渲染（G6 前置 / G11 自检）：公式树派生与基础度量两条路径。

    源列 hidden/masked fail-closed（G8 权限语义），渲染产物留给 G11 扫描。
    """
    metrics: list[ResolvedMetric] = []
    hidden_keys = frozenset(getattr(ctx.column_policy, "hidden", ()) or ()) if ctx.column_policy else frozenset()
    masked_map = dict(getattr(ctx.column_policy, "masked", {}) or {}) if ctx.column_policy else {}
    table_schemas = await lookup.table_schemas()
    for card in metric_cards:
        formula_tree = card.formula if isinstance(card.formula, dict) and card.formula else None
        has_expression = isinstance(card.expression, dict) and bool(card.expression)
        if formula_tree and has_expression:
            fail_gate(
                report,
                "G11",
                ErrorCode.E_COMPILE_FAILED,
                f"指标 {card.name} 同时登记了 expression 与 formula，二者只能取其一",
                hint="请修正指标卡：基础度量填 expression，派生指标填 formula",
            )

        if formula_tree and not has_expression:
            # ── B4 派生指标公式树 ─────────────────────────
            try:
                leaves = await formula.collect_formula_leaves(formula_tree, lookup, card.name)
            except ValueError as exc:
                fail_gate(report, "G11", ErrorCode.E_COMPILE_FAILED, f"派生指标公式树非法: {card.name} - {exc}")
                continue
            # 叶子度量源列的 hidden/masked fail-closed（与基础指标同规则）
            for leaf in leaves:
                leaf_field = str((leaf.expression or {}).get("field") or "")
                for source in await lookup.match_columns(leaf_field) if leaf_field else []:
                    if (source.schema, source.table, source.name) in hidden_keys:
                        fail_gate(
                            report,
                            "G8",
                            ErrorCode.E_PERMISSION_DENIED,
                            f"派生指标 {card.name} 的叶子 {leaf.name} 度量源列被隐藏: "
                            f"{source.schema}.{source.table}.{source.name}",
                            hint="请调整列策略或更换公式叶子指标",
                        )
                    if (source.schema, source.table, source.name) in masked_map:
                        fail_gate(
                            report,
                            "G8",
                            ErrorCode.E_PERMISSION_DENIED,
                            f"派生指标 {card.name} 的叶子 {leaf.name} 度量源列被脱敏，不能用于聚合: "
                            f"{source.schema}.{source.table}.{source.name}",
                            hint="请调整列策略或更换公式叶子指标",
                        )
            # v1 同源限制：跨表叶子须按维度对齐子查询后相除（对齐形态属后续阶段），
            # 直接在 JOIN 结果上组合聚合会在扇出侧放大 → fail-closed
            leaf_sources: set[str] = set()
            for leaf in leaves:
                leaf_sources.add(await formula.leaf_source_table(leaf, lookup))
            leaf_sources.discard("")
            if len(leaf_sources) > 1:
                fail_gate(
                    report,
                    "G10",
                    ErrorCode.E_UNSUPPORTED,
                    f"派生指标 {card.name} 的分子分母来自多张表（{', '.join(sorted(leaf_sources))}），"
                    "须按维度对齐后计算，契约暂不支持跨表公式直接组合",
                    hint="请拆为两个指标分别查询后自行对比，或等待跨表对齐子查询形态支持",
                )

            async def leaf_render(leaf_card: MetricCard) -> str:
                prefer = (
                    frozenset({(leaf_schema, leaf_card.table_name)})
                    if leaf_card.table_name and (leaf_schema := table_schemas.get(leaf_card.table_name))
                    else frozenset()
                )
                return await render_metric_expression(leaf_card.expression, lookup, leaf_card.name, hidden_keys, prefer)

            try:
                expression_sql = await formula.render_formula(formula_tree, lookup, leaf_render, card.name)
            except ValueError as exc:
                fail_gate(report, "G11", ErrorCode.E_COMPILE_FAILED, f"派生指标公式渲染失败: {card.name} - {exc}")
                continue
            metrics.append(
                ResolvedMetric(
                    name=card.name,
                    expression=expression_sql,
                    default_filters=card.default_filters,
                    semantic_binding=card.semantic_binding,
                    is_derived=True,
                    leaf_bindings=tuple(leaf.semantic_binding for leaf in leaves),
                    formula_desc=formula.formula_description(formula_tree),
                    formula=formula_tree,
                    time_column=(
                        ColumnRef(
                            schema=time_column.schema,
                            table=time_column.table,
                            column=time_column.name,
                            data_type=time_column.data_type,
                            role=time_column.role,
                            logical=time_column.name,
                        )
                        if time_column
                        else None
                    ),
                )
            )
            continue

        # ── 基础度量路径 ──────────────────────────────
        # masked/hidden 源列不能做聚合：先脱敏再聚合会改变口径，后脱敏则无法沿源字段生效 → fail-closed
        source_field = str(card.expression.get("field") or "") if isinstance(card.expression, dict) else ""
        for source in await lookup.match_columns(source_field) if source_field else []:
            if (source.schema, source.table, source.name) in hidden_keys:
                fail_gate(
                    report,
                    "G8",
                    ErrorCode.E_PERMISSION_DENIED,
                    f"指标 {card.name} 的度量源列被隐藏: {source.schema}.{source.table}.{source.name}",
                    hint="请改用未隐藏的已登记度量列，或由管理员调整列策略",
                )
            if (source.schema, source.table, source.name) in masked_map:
                fail_gate(
                    report,
                    "G8",
                    ErrorCode.E_PERMISSION_DENIED,
                    f"指标 {card.name} 的度量源列被脱敏，不能用于聚合: {source.schema}.{source.table}.{source.name}",
                    hint="请改用未脱敏的已登记度量列，或由管理员调整列策略",
                )
        prefer = (
            frozenset({(table_schemas.get(card.table_name, ""), card.table_name)}) if card.table_name else frozenset()
        )
        try:
            expression_sql = await render_metric_expression(card.expression, lookup, card.name, hidden_keys, prefer)
        except ValueError as exc:
            fail_gate(report, "G11", ErrorCode.E_COMPILE_FAILED, f"指标度量定义非法: {card.name} - {exc}")
            continue
        metrics.append(
            ResolvedMetric(
                name=card.name,
                expression=expression_sql,
                default_filters=card.default_filters,
                semantic_binding=card.semantic_binding,
                time_column=(
                    ColumnRef(
                        schema=time_column.schema,
                        table=time_column.table,
                        column=time_column.name,
                        data_type=time_column.data_type,
                        role=time_column.role,
                        logical=time_column.name,
                    )
                    if time_column
                    else None
                ),
            )
        )
    return metrics


def check_metric_expressions(metrics: list[ResolvedMetric], report: GateReport) -> None:
    """G10 表达力 + G11 编译自检：渲染产物纵深防御扫描（窗口/CTE/写片段拒绝）。

    expression 已由 render_metric_expression 从结构化定义渲染为受控 SQL；
    此处正则为纵深防御（防手写/旧数据混入非法片段），正常路径不会命中。
    """
    for metric in metrics:
        expression = metric.expression or ""
        if not expression.strip():
            fail_gate(report, "G11", ErrorCode.E_COMPILE_FAILED, f"指标度量渲染结果为空: {metric.name}")
        if UNSAFE_FRAGMENT.search(expression) or WRITE_EXPR.search(expression):
            fail_gate(report, "G11", ErrorCode.E_UNSAFE_SQL, f"指标度量渲染含非法片段: {metric.name}")
        if UNSUPPORTED_EXPR.search(expression):
            fail_gate(
                report,
                "G10",
                ErrorCode.E_UNSUPPORTED,
                f"指标度量需要窗口/CTE/集合运算，契约不支持: {metric.name}",
                hint="请回退 raw SQL 通道并标记未走契约校验",
            )
