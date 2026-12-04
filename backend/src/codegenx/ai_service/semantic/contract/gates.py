"""G1-G10 就绪门禁：intent + 语义层元数据 → ResolvedQuery（docs/问答设计.md §2.3、§5.2）。

按序执行、短路；失败抛 QAError（可澄清类附 candidates）。
G7 仅做数据源/schema 白名单校验，行级过滤与列脱敏留待后续接入。
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict, deque
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from codegenx.ai_service.semantic.contract import store
from codegenx.ai_service.semantic.contract.errors import ErrorCode, QAError
from codegenx.ai_service.semantic.contract.intent import GRAINS, QueryIntent, TimeSpec
from codegenx.ai_service.semantic.contract.time_parser import parse_time

# 需要回退 raw SQL 的表达式特征（窗口/CTE/子查询/集合运算）
_UNSUPPORTED_EXPR = re.compile(r"\b(over|union|intersect|except|with|select)\b", re.IGNORECASE)
# 物理写操作：指标表达式出现即拒绝
_WRITE_EXPR = re.compile(r"\b(insert|update|delete|drop|alter|create|truncate)\b", re.IGNORECASE)
_UNSAFE_FRAGMENT = re.compile(r";|--|/\*|\*/")

TableKey = tuple[str, str]  # (schema, table)


# ═══════════════════════════════════════════════════════════
# 解析产物
# ═══════════════════════════════════════════════════════════


@dataclass(frozen=True)
class ColumnRef:
    """已解析的物理列引用（标识符全部来自语义层）。"""

    schema: str
    table: str
    column: str
    data_type: str = ""
    role: str = "unknown"
    logical: str = ""


@dataclass
class ResolvedMetric:
    name: str
    expression: str
    default_filters: str = ""
    time_column: ColumnRef | None = None


@dataclass
class ResolvedFilter:
    column: ColumnRef
    op: str
    values: list[Any] = field(default_factory=list)


@dataclass
class ResolvedTime:
    start: datetime
    end: datetime
    preset: str
    basis: str
    grain: str
    timezone: str
    column: ColumnRef


@dataclass
class ResolvedOrder:
    field: str
    dir: str = "asc"


@dataclass
class JoinStep:
    left_schema: str
    left_table: str
    right_schema: str
    right_table: str
    left_columns: list[str]
    right_columns: list[str]
    join_type: str = "left"
    rel_type: str = ""
    confidence: float = 0.0
    verified: bool = True


@dataclass
class ResolvedQuery:
    datasource: str
    datasource_id: int
    base_schema: str
    base_table: str
    base_primary_key: list[str]
    metrics: list[ResolvedMetric]
    dimensions: list[ColumnRef]
    fields: list[ColumnRef]
    detail: bool
    filters: list[ResolvedFilter]
    time: ResolvedTime | None
    grain: str
    grain_column: ColumnRef | None
    orders: list[ResolvedOrder]
    limit: int
    join_plan: list[JoinStep]
    tables: list[str]
    compare: str
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "datasource": self.datasource,
            "datasource_id": self.datasource_id,
            "base_schema": self.base_schema,
            "base_table": self.base_table,
            "base_primary_key": list(self.base_primary_key),
            "metrics": [
                {
                    "name": m.name,
                    "expression": m.expression,
                    "default_filters": m.default_filters,
                    "time_column": _ref_dict(m.time_column) if m.time_column else None,
                }
                for m in self.metrics
            ],
            "dimensions": [_ref_dict(d) for d in self.dimensions],
            "fields": [_ref_dict(f) for f in self.fields],
            "detail": self.detail,
            "filters": [{"column": _ref_dict(f.column), "op": f.op, "values": f.values} for f in self.filters],
            "time": (
                {
                    "start": self.time.start.isoformat(),
                    "end": self.time.end.isoformat(),
                    "preset": self.time.preset,
                    "basis": self.time.basis,
                    "grain": self.time.grain,
                    "timezone": self.time.timezone,
                    "column": _ref_dict(self.time.column),
                }
                if self.time
                else None
            ),
            "grain": self.grain,
            "grain_column": _ref_dict(self.grain_column) if self.grain_column else None,
            "orders": [asdict(o) for o in self.orders],
            "limit": self.limit,
            "join_plan": [asdict(s) for s in self.join_plan],
            "tables": list(self.tables),
            "compare": self.compare,
            "notes": list(self.notes),
        }


def _ref_dict(ref: ColumnRef | None) -> dict | None:
    if ref is None:
        return None
    return asdict(ref)


@dataclass(frozen=True)
class GateResult:
    name: str
    passed: bool
    code: str = ""
    message: str = ""


@dataclass
class GateReport:
    """每条门禁的通过情况；失败门禁携带错误码与原因。"""

    items: list[GateResult] = field(default_factory=list)

    def add(self, name: str, passed: bool, code: str = "", message: str = "") -> None:
        self.items.append(GateResult(name, bool(passed), code, message))

    @property
    def passed(self) -> bool:
        return bool(self.items) and all(item.passed for item in self.items)

    def to_list(self) -> list[dict]:
        return [asdict(item) for item in self.items]


@dataclass
class GateContext:
    """门禁运行上下文：数据源、会话白名单与上限参数。"""

    datasource: str
    datasource_id: int
    schema: str = ""
    available_schemas: list[str] = field(default_factory=list)
    default_limit: int = 100
    max_limit: int = 1000
    timezone: str = "Asia/Shanghai"
    default_basis: str = "natural"
    default_preset: str = "last_30d"
    max_join_hops: int = 3


# ═══════════════════════════════════════════════════════════
# 匹配工具
# ═══════════════════════════════════════════════════════════


def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


def _same_value(left: Any, right: Any) -> bool:
    if left == right:
        return True
    return _norm(left) == _norm(right)


def _is_physical_object(meta: store.SemanticMeta, name: str) -> bool:
    """识别 intent 中夹带的物理对象名（schema.table 或已知表名）。"""
    text = str(name or "").strip()
    if "." in text:
        return True
    key = _norm(text)
    return any(_norm(c.table) == key for c in meta.columns)


def _domain_items(domain: Any) -> list[Any]:
    """把 value_domain 归一为候选值列表（支持列表 / 映射两种形态）。"""
    if domain is None:
        return []
    if isinstance(domain, dict):
        values = domain.get("values")
        if isinstance(values, list):
            return list(values)
        return [k for k in domain if k != "values"]
    if isinstance(domain, list):
        result = []
        for item in domain:
            if isinstance(item, dict):
                if "value" in item:
                    result.append(item["value"])
                elif "code" in item:
                    result.append(item["code"])
            else:
                result.append(item)
        return result
    return []


def _canonical_value(value: Any, domain: Any) -> tuple[Any, bool]:
    """把过滤值映射到值域内的标准值；无值域时不校验。"""
    items = _domain_items(domain)
    if not items:
        return value, True
    for candidate in items:
        if _same_value(value, candidate):
            return candidate, True
    # 映射形态：{标准值: [同义词...]}
    if isinstance(domain, dict):
        for canonical, aliases in domain.items():
            if canonical == "values" or not isinstance(aliases, (list, tuple)):
                continue
            if any(_same_value(value, alias) for alias in aliases):
                return canonical, True
    return value, False


# ═══════════════════════════════════════════════════════════
# JOIN 图
# ═══════════════════════════════════════════════════════════


def _build_adjacency(relations: list[store.RelationEdge]):
    adjacency: dict[TableKey, list[tuple[TableKey, store.RelationEdge, bool]]] = defaultdict(list)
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


# ═══════════════════════════════════════════════════════════
# 门禁主流程
# ═══════════════════════════════════════════════════════════


def _fail(
    report: GateReport,
    gate: str,
    code: ErrorCode,
    message: str,
    candidates: list[Any] | None = None,
    hint: str = "",
) -> None:
    report.add(gate, False, code.value, message)
    error = QAError(code, message, candidates=candidates, hint=hint)
    error.gate_report = report
    raise error


def run_gates(
    intent: QueryIntent,
    meta: store.SemanticMeta,
    ctx: GateContext,
) -> tuple[ResolvedQuery, GateReport]:
    """按 G1-G10 顺序校验并产出归一化查询；不通过抛 QAError。"""
    report = GateReport()

    # ── G1 完整性 ─────────────────────────────────────────
    if not intent.metrics and not intent.fields:
        _fail(
            report,
            "G1",
            ErrorCode.E_INTENT_INCOMPLETE,
            "至少需要一个指标，或至少一个明细列",
            hint="请补充 metrics 或 fields",
        )
    if intent.limit < 0:
        _fail(report, "G1", ErrorCode.E_INTENT_INCOMPLETE, "limit 不能为负数")
    if intent.compare and not intent.metrics:
        _fail(report, "G1", ErrorCode.E_INTENT_INCOMPLETE, "同环比对比必须包含指标", hint="明细查询不支持 compare")
    report.add("G1", True)

    # ── G2 名称解析 ───────────────────────────────────────
    metric_names = list(dict.fromkeys([*intent.metrics, *intent.derived]))
    metric_cards: list[store.MetricCard] = []
    for name in metric_names:
        matches = meta.match_metrics(name)
        if not matches:
            if _is_physical_object(meta, name):
                _fail(
                    report,
                    "G2",
                    ErrorCode.E_UNSAFE_SQL,
                    f"intent 携带物理对象名: {name}",
                    hint="intent 只允许语义层逻辑名，禁止表名/schema 名",
                )
            _fail(
                report,
                "G2",
                ErrorCode.E_METRIC_AMBIGUOUS,
                f"语义层未登记指标: {name}",
                candidates=[m.name for m in meta.metrics if m.status == "verified"][:30],
                hint="只能使用已登记且已审核的指标，禁止相近替换",
            )
        if len(matches) > 1:
            verified = [m for m in matches if m.status == "verified"]
            if len(verified) != 1:
                _fail(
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
            _fail(
                report,
                "G2",
                ErrorCode.E_METRIC_AMBIGUOUS,
                f"指标未审核，不可用于契约查询: {card.name}",
                candidates=[card.name],
                hint="请先在语义层完成人工审核（status=verified）",
            )
        if card not in metric_cards:
            metric_cards.append(card)

    # 明细分支：无指标（含派生）且有选列；有指标时 fields 不参与
    detail_mode = bool(not metric_cards and intent.fields)

    dimension_cards: list[store.ColumnCard] = []
    for name in dict.fromkeys(intent.dimensions):
        matches = meta.match_columns(name)
        if not matches:
            if _is_physical_object(meta, name):
                _fail(report, "G2", ErrorCode.E_UNSAFE_SQL, f"intent 携带物理对象名: {name}")
            _fail(
                report,
                "G2",
                ErrorCode.E_DIM_AMBIGUOUS,
                f"语义层未登记维度: {name}",
                candidates=sorted({c.name for c in meta.columns if c.role == "dimension"})[:30],
                hint="只能使用已登记维度",
            )
        distinct = {(c.schema, c.table, c.name) for c in matches}
        if len(distinct) > 1:
            _fail(
                report,
                "G2",
                ErrorCode.E_DIM_AMBIGUOUS,
                f"维度名不唯一: {name}",
                candidates=[f"{c.schema}.{c.table}.{c.name}" for c in matches],
                hint="请补充限定名或收敛语义层同义词",
            )
        card = matches[0]
        if card.table_status != "verified":
            _fail(
                report,
                "G2",
                ErrorCode.E_DIM_AMBIGUOUS,
                f"维度所属表未审核: {card.schema}.{card.table}",
                candidates=[f"{card.schema}.{card.table}.{card.name}"],
                hint="请先完成表级 verified 审核",
            )
        if metric_cards:
            # 维度必须落在指标声明的可用维度内（禁止任意维度下钻）
            allowed = {_norm(item) for m in metric_cards for item in m.dimensions}
            if not ({_norm(name), _norm(card.name)} & allowed):
                _fail(
                    report,
                    "G2",
                    ErrorCode.E_DIM_AMBIGUOUS,
                    f"维度不在指标可用维度内: {name}",
                    candidates=sorted(allowed)[:30] or None,
                    hint="请在语义层把该维度加入指标 dimensions，或更换维度",
                )
        dimension_cards.append(card)

    # 明细列：命中且表 verified 即可；角色保持宽松（measure/time/key 均可输出）
    field_cards: list[store.ColumnCard] = []
    if detail_mode:
        for name in dict.fromkeys(intent.fields):
            matches = meta.match_columns(name)
            if not matches:
                if _is_physical_object(meta, name):
                    _fail(report, "G2", ErrorCode.E_UNSAFE_SQL, f"intent 携带物理对象名: {name}")
                _fail(
                    report,
                    "G2",
                    ErrorCode.E_DIM_AMBIGUOUS,
                    f"语义层未登记明细字段: {name}",
                    candidates=sorted({c.name for c in meta.columns})[:30],
                    hint="只能使用已登记列的逻辑名",
                )
            distinct = {(c.schema, c.table, c.name) for c in matches}
            if len(distinct) > 1:
                _fail(
                    report,
                    "G2",
                    ErrorCode.E_DIM_AMBIGUOUS,
                    f"明细字段名不唯一: {name}",
                    candidates=[f"{c.schema}.{c.table}.{c.name}" for c in matches],
                    hint="请补充限定名或收敛语义层同义词",
                )
            card = matches[0]
            if card.table_status != "verified":
                _fail(
                    report,
                    "G2",
                    ErrorCode.E_DIM_AMBIGUOUS,
                    f"明细字段所属表未审核: {card.schema}.{card.table}",
                    candidates=[f"{card.schema}.{card.table}.{card.name}"],
                    hint="请先完成表级 verified 审核",
                )
            field_cards.append(card)

    filter_cards: list[store.ColumnCard] = []
    for spec in intent.filters:
        matches = meta.match_columns(spec.field)
        if not matches:
            _fail(
                report,
                "G2",
                ErrorCode.E_DIM_AMBIGUOUS,
                f"语义层未登记过滤字段: {spec.field}",
                candidates=sorted({c.name for c in meta.columns})[:30],
            )
        distinct = {(c.schema, c.table, c.name) for c in matches}
        if len(distinct) > 1:
            _fail(
                report,
                "G2",
                ErrorCode.E_DIM_AMBIGUOUS,
                f"过滤字段不唯一: {spec.field}",
                candidates=[f"{c.schema}.{c.table}.{c.name}" for c in matches],
            )
        card = matches[0]
        if card.table_status != "verified":
            _fail(
                report,
                "G2",
                ErrorCode.E_DIM_AMBIGUOUS,
                f"过滤字段所属表未审核: {card.schema}.{card.table}",
                candidates=[f"{card.schema}.{card.table}.{card.name}"],
                hint="请先完成表级 verified 审核",
            )
        filter_cards.append(card)
    report.add("G2", True)

    # ── G3 角色匹配 ───────────────────────────────────────
    for name, card in zip(dict.fromkeys(intent.dimensions), dimension_cards, strict=False):
        if card.role != "dimension":
            _fail(
                report,
                "G3",
                ErrorCode.E_ROLE_MISMATCH,
                f"{name} 的列角色为 {card.role}，不能作为分组维度",
                hint="分组维度必须在语义层标注 role=dimension",
            )
    for spec, card in zip(intent.filters, filter_cards, strict=False):
        if card.role == "measure":
            _fail(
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

    # ── G4 时间确定性 ─────────────────────────────────────
    metrics: list[ResolvedMetric] = []
    time_column: store.ColumnCard | None = None
    resolved_time = None
    grain = ""
    time_spec: TimeSpec | None = intent.time
    auto_time = False
    notes: list[str] = []
    has_time = time_spec is not None and bool(time_spec.preset or time_spec.start or time_spec.end)

    if detail_mode:
        # 明细无指标，无法提供 default_time_field：取选中列中首个 role=time 的列
        if has_time:
            start, end, resolved = parse_time(time_spec, tz_name=ctx.timezone)
            candidates = [*fields, *dimensions]
            for card in filter_cards:
                candidates.append(
                    ColumnRef(
                        schema=card.schema,
                        table=card.table,
                        column=card.name,
                        data_type=card.data_type,
                        role=card.role,
                        logical=card.name,
                    )
                )
            time_ref = next((ref for ref in candidates if ref.role == "time"), None)
            if time_ref is None:
                notes.append("明细查询未选中时间列，已忽略时间条件")
            else:
                resolved_time = ResolvedTime(
                    start=start,
                    end=end,
                    preset=resolved.get("preset", ""),
                    basis=resolved.get("basis", ""),
                    grain=resolved.get("grain", ""),
                    timezone=resolved.get("timezone", ctx.timezone),
                    column=time_ref,
                )
        # 未给时间时不补默认时间；明细不生成时间粒度分组
    else:
        if has_time:
            grain = time_spec.grain
        elif metric_cards:
            # 未给时间：按指标 default_time_field + 平台默认预设补全
            declared = [c.default_time_field for c in metric_cards if c.default_time_field]
            if not declared:
                _fail(
                    report,
                    "G4",
                    ErrorCode.E_TIME_UNDEFINED,
                    "未提供时间，且指标未绑定默认时间字段",
                    hint="请让用户明确时间范围，或在语义层补充 default_time_field",
                )
            if len(set(declared)) > 1:
                _fail(
                    report,
                    "G4",
                    ErrorCode.E_TIME_UNDEFINED,
                    "多指标默认时间字段不一致，无法自动补全",
                    hint="请显式给出时间范围",
                )
            time_spec = TimeSpec(preset=ctx.default_preset)
            auto_time = True

        if time_spec is not None and (time_spec.preset or time_spec.start or time_spec.end):
            start, end, resolved = parse_time(time_spec, tz_name=ctx.timezone)
            # 时间字段：指标 default_time_field 优先；无指标时退到唯一 role=time 列
            declared = [c.default_time_field for c in metric_cards if c.default_time_field]
            if len(set(declared)) > 1:
                _fail(
                    report,
                    "G4",
                    ErrorCode.E_TIME_UNDEFINED,
                    "多指标默认时间字段不一致，无法确定时间作用列",
                    hint="请拆分查询或统一指标的 default_time_field",
                )
            field_name = declared[0] if declared else ""
            if not field_name:
                time_names = {c.name for c in meta.columns if c.role == "time"}
                if len(time_names) == 1:
                    field_name = next(iter(time_names))
            if not field_name:
                _fail(
                    report,
                    "G4",
                    ErrorCode.E_TIME_UNDEFINED,
                    "时间已给出，但无法确定作用于哪个时间字段",
                    candidates=sorted({c.name for c in meta.columns if c.role == "time"})[:20],
                    hint="请在语义层为指标绑定 default_time_field",
                )
            matches = meta.match_columns(field_name)
            matches = [c for c in matches if c.role == "time"]
            if not matches:
                _fail(
                    report,
                    "G4",
                    ErrorCode.E_TIME_UNDEFINED,
                    f"时间字段无法解析或无 role=time: {field_name}",
                    candidates=[c.name for c in meta.columns if c.role == "time"][:20],
                    hint="时间过滤只作用于 role=time 的列",
                )
            distinct = {(c.schema, c.table, c.name) for c in matches}
            if len(distinct) > 1:
                _fail(
                    report,
                    "G4",
                    ErrorCode.E_TIME_UNDEFINED,
                    f"时间字段不唯一: {field_name}",
                    candidates=[f"{c.schema}.{c.table}.{c.name}" for c in matches],
                )
            time_column = matches[0]
            if time_column.table_status != "verified":
                _fail(
                    report,
                    "G4",
                    ErrorCode.E_TIME_UNDEFINED,
                    f"时间字段所属表未审核: {time_column.schema}.{time_column.table}",
                    candidates=[f"{time_column.schema}.{time_column.table}.{time_column.name}"],
                    hint="请先完成表级 verified 审核",
                )
            resolved_time = ResolvedTime(
                start=start,
                end=end,
                preset=resolved.get("preset", ""),
                basis=resolved.get("basis", ""),
                grain=resolved.get("grain", "") or grain,
                timezone=resolved.get("timezone", ctx.timezone),
                column=ColumnRef(
                    schema=time_column.schema,
                    table=time_column.table,
                    column=time_column.name,
                    data_type=time_column.data_type,
                    role=time_column.role,
                    logical=field_name,
                ),
            )
            grain = resolved_time.grain
    report.add("G4", True, message="未使用时间维度" if resolved_time is None else "")

    # ── G5 值域校验 ───────────────────────────────────────
    resolved_filters: list[ResolvedFilter] = []
    for spec, card in zip(intent.filters, filter_cards, strict=False):
        values = list(spec.values)
        if spec.op in ("is_null", "is_not_null"):
            if values:
                _fail(report, "G5", ErrorCode.E_INTENT_INCOMPLETE, f"{spec.op} 不接受 values: {spec.field}")
        elif spec.op == "between":
            if len(values) != 2:
                _fail(report, "G5", ErrorCode.E_INTENT_INCOMPLETE, f"between 需要 2 个值: {spec.field}")
        elif spec.op in ("in", "not_in"):
            if not values:
                _fail(report, "G5", ErrorCode.E_INTENT_INCOMPLETE, f"{spec.op} 至少需要 1 个值: {spec.field}")
        else:
            if len(values) != 1:
                _fail(report, "G5", ErrorCode.E_INTENT_INCOMPLETE, f"{spec.op} 需要且仅需 1 个值: {spec.field}")

        canonical: list[Any] = []
        for value in values:
            mapped, ok = _canonical_value(value, card.value_domain)
            if not ok:
                _fail(
                    report,
                    "G5",
                    ErrorCode.E_VALUE_NOT_IN_DOMAIN,
                    f"过滤值不在值域内: {spec.field}={value!r}",
                    candidates=_domain_items(card.value_domain)[:20],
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

    # ── G6 JOIN 合法性 ────────────────────────────────────
    for card in metric_cards:
        metrics.append(
            ResolvedMetric(
                name=card.name,
                expression=card.expression,
                default_filters=card.default_filters,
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

    base = _pick_base(metrics, dimensions, resolved_filters, fields)
    if base is None:
        _fail(
            report,
            "G6",
            ErrorCode.E_COMPILE_FAILED,
            "无法确定指标来源表（缺少 default_time_field / 维度 / 过滤 / 明细列）",
            hint="请在语义层补充 default_time_field 或声明指标可下钻维度",
        )

    adjacency = _build_adjacency(meta.relations)
    required: list[TableKey] = []
    for ref in [*dimensions, *fields, *[f.column for f in resolved_filters]]:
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
            _fail(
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

    # ── G7 权限（最小实现） ───────────────────────────────
    _check_permission(report, ctx, base, required)
    report.add("G7", True, message="行级过滤/列脱敏待接入")

    # ── G8 安全 ───────────────────────────────────────────
    intent.reject_unsafe_literals()
    limit = int(intent.limit or ctx.default_limit)
    if limit <= 0:
        limit = ctx.default_limit
    if limit > ctx.max_limit:
        limit = ctx.max_limit
        notes.append(f"limit 超过上限，已收敛为 {ctx.max_limit}")
    report.add("G8", True)

    # ── G9 表达力 ─────────────────────────────────────────
    for metric in metrics:
        expression = metric.expression or ""
        if not expression.strip():
            _fail(report, "G9", ErrorCode.E_COMPILE_FAILED, f"指标表达式为空: {metric.name}")
        if _UNSAFE_FRAGMENT.search(expression) or _WRITE_EXPR.search(expression):
            _fail(report, "G9", ErrorCode.E_UNSAFE_SQL, f"指标表达式含非法片段: {metric.name}")
        if _UNSUPPORTED_EXPR.search(expression):
            _fail(
                report,
                "G9",
                ErrorCode.E_UNSUPPORTED,
                f"指标表达式需要窗口/CTE/集合运算，契约不支持: {metric.name}",
                hint="请回退 raw SQL 通道并标记未走契约校验",
            )
    if grain and grain not in GRAINS:
        _fail(report, "G9", ErrorCode.E_UNSUPPORTED, f"不支持的时间粒度: {grain}")
    report.add("G9", True)

    # ── G10 自检 ──────────────────────────────────────────
    output_names = [m.name for m in metrics] + [d.logical for d in dimensions]
    if detail_mode:
        output_names += [f.logical for f in fields]
    if len(set(output_names)) != len(output_names):
        _fail(report, "G10", ErrorCode.E_COMPILE_FAILED, "输出列存在重名")
    # 时间粒度维也可参与排序（别名由编译器生成）
    if grain and time_column is not None and time_column.name not in output_names:
        output_names.append(time_column.name)
    orders: list[ResolvedOrder] = []
    for order in intent.order:
        if order.field not in output_names:
            _fail(
                report,
                "G10",
                ErrorCode.E_COMPILE_FAILED,
                f"排序字段不在输出列: {order.field}",
                candidates=output_names,
            )
        orders.append(ResolvedOrder(field=order.field, dir=order.dir))
    report.add("G10", True)

    base_pk: list[str] = []
    for card in meta.columns:
        if (card.schema, card.table) == base and card.primary_key:
            base_pk = list(card.primary_key)
            break

    tables = [f"{base[0]}.{base[1]}"] if base[0] else [base[1]]
    for step in join_plan:
        ref = f"{step.right_schema}.{step.right_table}" if step.right_schema else step.right_table
        if ref not in tables:
            tables.append(ref)

    if auto_time:
        notes.append(
            f"未提供时间，已按指标默认时间字段补全 {resolved_time.preset} 区间"
            if resolved_time
            else "未提供时间，按平台默认口径补全"
        )

    resolved_query = ResolvedQuery(
        datasource=meta.datasource or ctx.datasource,
        datasource_id=meta.datasource_id or ctx.datasource_id,
        base_schema=base[0],
        base_table=base[1],
        base_primary_key=base_pk,
        metrics=metrics,
        dimensions=dimensions,
        fields=fields,
        detail=detail_mode,
        filters=resolved_filters,
        time=resolved_time,
        grain=grain,
        grain_column=resolved_time.column if (resolved_time and grain) else None,
        orders=orders,
        limit=limit,
        join_plan=join_plan,
        tables=tables,
        compare=intent.compare or "",
        notes=notes,
    )
    return resolved_query, report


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


def _check_permission(
    report: GateReport,
    ctx: GateContext,
    base: TableKey,
    required: list[TableKey],
) -> None:
    """G7 最小实现：会话 available_schemas 与数据源/schema 一致。

    行级过滤强制注入、列级隐藏/脱敏尚未接入（TODO）。
    """
    pairs: list[tuple[str, str]] = []
    for item in ctx.available_schemas:
        text = str(item or "").strip()
        if not text:
            continue
        datasource, _, schema = text.partition(".")
        pairs.append((datasource.lower(), schema.lower()))
    if not pairs:
        return
    allowed_ds = {ds for ds, _ in pairs}
    if ctx.datasource.lower() not in allowed_ds:
        _fail(
            report,
            "G7",
            ErrorCode.E_PERMISSION_DENIED,
            f"当前会话未授权数据源: {ctx.datasource}",
            candidates=sorted(allowed_ds),
        )
    allowed_schemas = {schema for ds, schema in pairs if ds == ctx.datasource.lower() and schema}
    if not allowed_schemas:
        return
    for schema, _table in [base, *required]:
        if schema and schema.lower() not in allowed_schemas:
            _fail(
                report,
                "G7",
                ErrorCode.E_PERMISSION_DENIED,
                f"当前会话未授权 schema: {schema}",
                candidates=sorted(allowed_schemas),
            )
