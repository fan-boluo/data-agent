"""G6 JOIN 规划：驱动表选择、verified 关系边最短路径（禁止隐式笛卡尔积）。"""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from dataclasses import dataclass

from codegenx.ai_service.metric_query.constants import ErrorCode
from codegenx.ai_service.metric_query.gate.column import (
    ColumnResolution,
)
from codegenx.ai_service.metric_query.gate.common import (
    TableKey,
    fail_gate,
    table_key,
)
from codegenx.ai_service.metric_query.gate.context import GateContext, GateReport
from codegenx.ai_service.metric_query.gate.ir import (
    ColumnRef,
    JoinStep,
    ResolvedFilter,
    ResolvedMetric,
    ResolvedTime,
)
from codegenx.ai_service.metric_query.lookup import SemanticLookup
from codegenx.ai_service.semantic.semantic_meta import RelationEdge


@dataclass
class JoinResolution:
    """G6 JOIN 解析产物：驱动表、必达表、路径、参与表与基表主键。"""

    base: TableKey
    required: list[TableKey]
    join_plan: list[JoinStep]
    tables: list[str]
    base_pk: list[str]


def _build_adjacency(relations: list[RelationEdge]):
    adjacency: dict[TableKey, list[tuple[TableKey, RelationEdge, bool]]] = defaultdict(list)
    for edge in relations:
        adjacency[edge.left_key].append((edge.right_key, edge, True))
        adjacency[edge.right_key].append((edge.left_key, edge, False))
    for key in adjacency:
        adjacency[key].sort(key=lambda item: (-item[1].confidence, item[1].id))
    return adjacency


def _find_path(adjacency, start: TableKey, goal: TableKey, max_hops: int):
    """BFS 最短路径；返回 [(table, edge, forward)]，首节点 edge 为 None。"""
    if start == goal:
        return [(start, None, True)]
    queue = deque([[(start, None, True)]])
    seen = {start}
    while queue:
        path = queue.popleft()
        node = path[-1][0]
        if len(path) - 1 >= max_hops:
            continue
        for nxt, edge, forward in adjacency.get(node, []):
            if nxt in seen:
                continue
            new_path = path + [(nxt, edge, forward)]
            if nxt == goal:
                return new_path
            seen.add(nxt)
            queue.append(new_path)
    return None


def _path_to_steps(path) -> list[JoinStep]:
    steps: list[JoinStep] = []
    for idx in range(1, len(path)):
        left, _, _ = path[idx - 1]
        right, edge, forward = path[idx]
        left_columns = list(edge.from_columns if forward else edge.to_columns)
        right_columns = list(edge.to_columns if forward else edge.from_columns)
        steps.append(
            JoinStep(
                left_schema=left[0],
                left_table=left[1],
                right_schema=right[0],
                right_table=right[1],
                left_columns=left_columns,
                right_columns=right_columns,
                join_type="left",
                rel_type=edge.rel_type,
                confidence=float(edge.confidence),
                verified=bool(edge.verified),
            )
        )
    return steps


def _neighbour_candidates(adjacency, base: TableKey) -> list[str]:
    return [f"{key[0]}.{key[1]}" for key, _, _ in adjacency.get(base, [])][:10]


def _pick_base(
    metrics: list[ResolvedMetric],
    dimensions: list[ColumnRef],
    filters: list[ResolvedFilter],
    fields: list[ColumnRef],
) -> TableKey | None:
    """来源表：指标默认时间字段优先，其次维度、过滤、明细列；取出现次数最多者。"""
    ordered: list[TableKey] = []
    for metric in metrics:
        if metric.time_column is not None:
            ordered.append((metric.time_column.schema, metric.time_column.table))
    for ref in dimensions:
        ordered.append((ref.schema, ref.table))
    for ref in fields:
        ordered.append((ref.schema, ref.table))
    for item in filters:
        ordered.append((item.column.schema, item.column.table))
    if not ordered:
        return None
    counts = Counter(ordered)
    best = max(counts.values())
    for key in ordered:
        if counts[key] == best:
            return key
    return None


async def build_join_plan(
    lookup: SemanticLookup,
    ctx: GateContext,
    report: GateReport,
    metrics: list[ResolvedMetric],
    resolution: ColumnResolution,
    resolved_filters: list[ResolvedFilter],
    resolved_time: ResolvedTime | None,
) -> JoinResolution:
    """G6 JOIN 合法性：基表选择 + verified 关系边最短路径（禁止隐式笛卡尔积）。"""
    base = _pick_base(metrics, resolution.dimensions, resolved_filters, resolution.fields)
    if base is None:
        fail_gate(
            report,
            "G6",
            ErrorCode.E_COMPILE_FAILED,
            "无法确定指标来源表（缺少 default_time_field / 维度 / 过滤 / 明细列）",
            hint="请在语义层补充 default_time_field 或声明指标可下钻维度",
        )

    adjacency = _build_adjacency(await lookup.relations())
    required: list[TableKey] = []
    for ref in [*resolution.dimensions, *resolution.fields, *[f.column for f in resolved_filters]]:
        key = (ref.schema, ref.table)
        if key not in required:
            required.append(key)
    if resolved_time is not None:
        key = (resolved_time.column.schema, resolved_time.column.table)
        if key not in required:
            required.append(key)

    join_plan: list[JoinStep] = []
    seen_edges: set[tuple] = set()
    for target in required:
        if target == base:
            continue
        path = _find_path(adjacency, base, target, ctx.max_join_hops)
        if path is None:
            fail_gate(
                report,
                "G6",
                ErrorCode.E_JOIN_UNVERIFIED,
                f"缺少已确认的 JOIN 路径: {base[0]}.{base[1]} -> {target[0]}.{target[1]}",
                candidates=_neighbour_candidates(adjacency, base),
                hint="请在语义层登记 verified 关系边，禁止隐式笛卡尔积",
            )
        for step in _path_to_steps(path):
            key = (
                frozenset({(step.left_schema, step.left_table), (step.right_schema, step.right_table)}),
                tuple(step.left_columns),
                tuple(step.right_columns),
            )
            if key in seen_edges:
                continue
            seen_edges.add(key)
            join_plan.append(step)
    report.add("G6", True)

    # 参与表 = base + 全部 JOIN 表；策略定位以此为准（_pick_base 只决定驱动表）
    tables = [table_key(base[0], base[1])]
    for step in join_plan:
        ref = table_key(step.right_schema, step.right_table)
        if ref not in tables:
            tables.append(ref)

    base_pk = await lookup.primary_key(base[0], base[1])
    return JoinResolution(base=base, required=required, join_plan=join_plan, tables=tables, base_pk=base_pk)
