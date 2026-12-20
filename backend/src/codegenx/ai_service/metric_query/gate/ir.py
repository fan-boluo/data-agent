"""编译契约 IR：门禁解析产物与编译器输入的数据结构。

本模块只放纯数据类与序列化辅助，不含任何门禁逻辑或 I/O；
由 gate/ 下的编译门禁产出，contract/compiler.py 消费。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

TableKey = tuple[str, str]  # (schema, table)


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
    semantic_binding: str = ""
    # B4 派生指标：formula 公式树渲染产物
    is_derived: bool = False
    leaf_bindings: tuple[str, ...] = ()  # 分子/分母叶子的口径版本（G7 校验 + 审计）
    formula_desc: str = ""  # 如 rented_order_cnt / rentable_vehicle_cnt
    # C1 验算：持久化公式树（{op, left, right}，叶子为 {metric: 名}），
    # 供执行期行内复算派生值；基础指标恒为 None
    formula: dict[str, Any] | None = None


@dataclass(frozen=True)
class ResolvedHaving:
    """HAVING 受限模板节点：对已声明指标的聚合结果做阈值比较。"""

    metric: str
    op: str
    value: float


@dataclass(frozen=True)
class ResolvedFilter:
    column: ColumnRef
    op: str
    values: list[Any] = field(default_factory=list)


@dataclass(frozen=True)
class ResolvedTime:
    start: datetime
    end: datetime
    preset: str
    basis: str
    grain: str
    timezone: str
    column: ColumnRef


@dataclass(frozen=True)
class ResolvedOrder:
    field: str
    dir: str = "asc"


@dataclass(frozen=True)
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
    # B4：HAVING 受限模板节点（对聚合结果的阈值比较）
    havings: list[ResolvedHaving] = field(default_factory=list)
    # B3：权限节点（IR 可校验/可留痕）+ 权限版本（进指纹）
    row_scope: list[RowScopeFilter] = field(default_factory=list)
    column_policy: dict[str, Any] = field(default_factory=dict)
    permission_version: str = ""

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
                    "semantic_binding": m.semantic_binding,
                    "time_column": _ref_dict(m.time_column) if m.time_column else None,
                    "is_derived": m.is_derived,
                    "leaf_bindings": list(m.leaf_bindings),
                    "formula_desc": m.formula_desc,
                    "formula": m.formula if m.is_derived else None,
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
            "havings": [asdict(h) for h in self.havings],
            "row_scope": [scope.to_dict() for scope in self.row_scope],
            "column_policy": dict(self.column_policy),
            "permission_version": self.permission_version,
        }


def _ref_dict(ref: ColumnRef | None) -> dict | None:
    if ref is None:
        return None
    return asdict(ref)


@dataclass(frozen=True)
class RowScopeFilter:
    """IR 中的行权限谓词节点：物理列 + 允许值集合（聚合前注入）。"""

    column: ColumnRef
    values: tuple[str, ...]
    scope_dim: str = ""
    required: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CaliberCheck:
    """G7 口径一致性判定结果：冲突清单 + 版本锁定映射（供审计/契约指纹）。"""

    conflicts: tuple[str, ...]
    lock: dict[str, str]  # {指标名: semantic_binding}

    @property
    def ok(self) -> bool:
        return not self.conflicts
