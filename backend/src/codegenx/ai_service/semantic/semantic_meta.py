"""语义层编译期 DTO：门禁消费的指标/列/关系卡片与轻量白名单。

只保留形状定义与纯函数匹配辅助；原全量快照容器 SemanticMeta 已删除——
门禁改由 SemanticLookup 按名称定向调用各表 service 取数，不再一次性搬整个语义层。

字段名严格对齐 gates/compiler 的消费方（match_* 返回列表、RelationEdge 带 left_key/right_key），
不得随意改字段，否则契约编译行为会变。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any


@dataclass(frozen=True)
class MetricCard:
    id: int
    name: str
    # 结构化度量 {field, aggregator, additive}（语义层设计.md §3），非 SQL 文本
    expression: dict[str, Any] | None
    default_filters: str = ""
    default_time_field: str = ""
    dimensions: tuple[str, ...] = ()
    synonyms: tuple[str, ...] = ()
    status: str = "draft"
    definition: str = ""
    semantic_binding: str = ""
    # ── B1 消歧素材 ──
    biz_name: str = ""
    family_id: str = ""
    discriminator: str = ""
    confusable_with: tuple[str, ...] = ()
    examples: tuple[str, ...] = ()
    table_name: str = ""
    # ── B4 编译期素材 ──
    formula: dict[str, Any] | None = None
    is_additive: bool = True
    effective_from: date | None = None
    output_format: str = ""
    unit: str = ""


@dataclass(frozen=True)
class ColumnCard:
    id: int
    table_id: int
    schema: str
    table: str
    name: str
    data_type: str = ""
    ordinal: int = 0
    role: str = "unknown"
    default_agg: str = ""
    value_domain: Any = None
    synonyms: tuple[str, ...] = ()
    primary_key: tuple[str, ...] = ()
    table_status: str = "draft"


@dataclass(frozen=True)
class RelationEdge:
    """表间关系边（无向使用）；verified 过滤在加载阶段完成。"""

    id: int
    from_schema: str
    from_table: str
    to_schema: str
    to_table: str
    from_columns: tuple[str, ...]
    to_columns: tuple[str, ...]
    rel_type: str = "declared"
    confidence: float = 0.0
    verified: bool = True

    @property
    def left_key(self) -> tuple[str, str]:
        return self.from_schema, self.from_table

    @property
    def right_key(self) -> tuple[str, str]:
        return self.to_schema, self.to_table


@dataclass(frozen=True)
class QueryWhitelist:
    """编译期白名单快照（轻量）：SQL 实际引用的表/列必须全部登记在内。

    只含表坐标与列名集合，不含卡片明细；供三道闸 T3 白名单比对使用。
    """

    tables: frozenset[tuple[str, str]] = frozenset()  # (schema, table)
    table_names: frozenset[str] = frozenset()  # 未限定 schema 时按表名匹配
    columns: frozenset[str] = frozenset()  # 已登记列名

    def merged(self, other: QueryWhitelist) -> QueryWhitelist:
        """与另一份白名单并集（列侧 + 关系边侧）。"""
        return QueryWhitelist(
            tables=self.tables | other.tables,
            table_names=self.table_names | other.table_names,
            columns=self.columns | other.columns,
        )


def match_metrics(cards: list[MetricCard], name: str) -> list[MetricCard]:
    """name / synonyms 精确匹配（纯函数），verified 优先。"""
    key = str(name or "").strip().lower()
    exact = [m for m in cards if m.name.strip().lower() == key]
    matches = exact or [m for m in cards if any(s.strip().lower() == key for s in m.synonyms)]
    return sorted(matches, key=lambda m: 0 if m.status == "verified" else 1)


def match_columns(cards: list[ColumnCard], name: str) -> list[ColumnCard]:
    """name / synonyms 精确匹配（纯函数），所属表 verified 优先。"""
    key = str(name or "").strip().lower()
    exact = [c for c in cards if c.name.strip().lower() == key]
    matches = exact or [c for c in cards if any(s.strip().lower() == key for s in c.synonyms)]
    return sorted(matches, key=lambda c: 0 if c.table_status == "verified" else 1)


def build_query_whitelist(columns: list[ColumnCard], relations: list[RelationEdge]) -> QueryWhitelist:
    """从内存卡片构建 T3 白名单（坐标与列名均小写化）。"""
    tables: set[tuple[str, str]] = set()
    table_names: set[str] = set()
    columns_set: set[str] = set()
    for c in columns:
        if c.table:
            tables.add((c.schema.strip().lower(), c.table.strip().lower()))
            table_names.add(c.table.strip().lower())
        if c.name:
            columns_set.add(c.name.strip().lower())
    for edge in relations:
        for schema, table in (edge.left_key, edge.right_key):
            if table:
                tables.add((str(schema or "").strip().lower(), table.strip().lower()))
                table_names.add(table.strip().lower())
    return QueryWhitelist(
        tables=frozenset(tables), table_names=frozenset(table_names), columns=frozenset(columns_set)
    )
