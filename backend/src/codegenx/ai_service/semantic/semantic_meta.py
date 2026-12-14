"""语义层内部 DTO：编译期消费的元数据卡片快照。

指标/列/关系边
形状与字段名严格对齐 gates/compiler 的消费方（match_metrics/match_columns 返回列表，
RelationEdge 带 left_key/right_key），不得随意改字段，否则契约编译行为会变。
"""

from __future__ import annotations

from dataclasses import dataclass, field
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
    # ── B1 消歧素材（A4 遗留：card 展示有但编译期快照缺，消歧需补投影）──
    biz_name: str = ""  # 展示业务名（别名置顶与问句生成优先用它）
    family_id: str = ""  # 指标族：同族候选走「默认+并行」，跨族走澄清
    discriminator: str = ""  # 判别说明：澄清问句据它生成（问业务不问 ID）
    confusable_with: tuple[str, ...] = ()  # 显式登记的易混指标名
    examples: tuple[str, ...] = ()  # 典型问法，进 rerank prompt
    table_name: str = ""  # 度量来源物理表（rerank 展示分子分母来源）
    # ── B4 编译期素材：派生公式树 / 可加性 / 口径生效日 / 展示口径 ──
    formula: dict[str, Any] | None = None  # 派生指标公式树 {op, left, right}；与 expression 二选一
    is_additive: bool = True  # 可加性：非可加指标禁止跨组再聚合（C1 验算消费）
    effective_from: date | None = None  # 口径生效日：版本路由判定依据
    output_format: str = ""  # percent 等，C1/G12 比率列声明来源
    unit: str = ""  # 展示单位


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


@dataclass
class SemanticMeta:
    datasource: str
    datasource_id: int
    metrics: list[MetricCard] = field(default_factory=list)
    columns: list[ColumnCard] = field(default_factory=list)
    relations: list[RelationEdge] = field(default_factory=list)

    # ── 名称匹配（精确，不做相似度替换）──────────────────────
    def match_metrics(self, name: str) -> list[MetricCard]:
        """name / synonyms 精确匹配，verified 优先。"""
        key = str(name or "").strip().lower()
        exact = [m for m in self.metrics if m.name.strip().lower() == key]
        matches = exact or [m for m in self.metrics if any(s.strip().lower() == key for s in m.synonyms)]
        return sorted(matches, key=lambda m: 0 if m.status == "verified" else 1)

    def match_columns(self, name: str) -> list[ColumnCard]:
        """name / synonyms 精确匹配，所属表 verified 优先。"""
        key = str(name or "").strip().lower()
        exact = [c for c in self.columns if c.name.strip().lower() == key]
        matches = exact or [c for c in self.columns if any(s.strip().lower() == key for s in c.synonyms)]
        return sorted(matches, key=lambda c: 0 if c.table_status == "verified" else 1)
