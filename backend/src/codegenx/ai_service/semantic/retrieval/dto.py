"""检索读侧 DTO：召回行的统一读出形状 + 卡片文本渲染内聚在 DTO 方法。

解决三件事：
  - 通道归一化：混合召回 / 别名精确 / 表名直查等通道 key 集与 JSONB 解码差异在
    from_row 收口，消费方不再各自防御式解析；
  - 渲染内聚：给 LLM 的卡片文本由 DTO 自身的 to_card / to_text / to_detail 产出，
    不再散落独立格式化模块；
  - 字段精简：DTO 只承载下游真正消费的字段（卡片渲染 + B1 消歧），仓库层不回传多余列。

与写入侧 MetricDTO、编译期 MetricCard 的边界：
  本模块只描述"检索命中行"（带 score），不承载写入契约，不进编译链路。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any


def _join(values: Any) -> str:
    """ARRAY/列表 → 逗号串（None/空返回空串）。"""
    return ",".join(str(v) for v in values or [])


@dataclass(frozen=True)
class MetricHit:
    """指标检索命中：两通道（混合召回 / 别名精确）归一化后的读出行。"""

    id: int
    name: str
    score: float
    biz_name: str = ""
    synonyms: tuple[str, ...] = ()
    definition: str = ""
    expression: dict[str, Any] = field(default_factory=dict)
    default_filters: str = ""
    grain: str = ""
    dimensions: tuple[str, ...] = ()
    status: str = "draft"
    family_id: str = ""
    discriminator: str = ""
    confusable_with: tuple[str, ...] = ()
    examples: tuple[str, ...] = ()
    table_name: str = ""

    @property
    def is_verified(self) -> bool:
        return self.status == "verified"

    @property
    def display_name(self) -> str:
        return self.biz_name or self.name

    @staticmethod
    def _json_dict(value: Any) -> dict[str, Any]:
        """JSONB 可能以 dict（asyncpg 已解码）或 str（裸 SQL 往返）回来，统一收口。"""
        if isinstance(value, dict):
            return value
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
            except (ValueError, TypeError):
                return {}
            return parsed if isinstance(parsed, dict) else {}
        return {}

    @staticmethod
    def _str_tuple(value: Any) -> tuple[str, ...]:
        """ARRAY 列 / 列表 / 单字符串统一成 str 元组。"""
        if value is None:
            return ()
        if isinstance(value, str):
            return (value,) if value else ()
        return tuple(str(x) for x in value)

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> MetricHit:
        """从检索行（dict）归一化；缺字段给安全缺省，不抛错。"""
        return cls(
            id=int(row.get("id") or 0),
            name=str(row.get("name") or ""),
            score=float(row.get("score") or 0.0),
            biz_name=str(row.get("biz_name") or ""),
            synonyms=cls._str_tuple(row.get("synonyms")),
            definition=str(row.get("definition") or ""),
            expression=cls._json_dict(row.get("expression")),
            default_filters=str(row.get("default_filters") or ""),
            grain=str(row.get("grain") or ""),
            dimensions=cls._str_tuple(row.get("dimensions")),
            status=str(row.get("status") or "draft"),
            family_id=str(row.get("family_id") or ""),
            discriminator=str(row.get("discriminator") or ""),
            confusable_with=cls._str_tuple(row.get("confusable_with")),
            examples=cls._str_tuple(row.get("examples")),
            table_name=str(row.get("table_name") or ""),
        )

    def to_card(self) -> str:
        """指标卡：一屏可读，不铺全量字段；draft 状态随卡标注。

        B1 消歧素材（判别说明/易混指标）直接决定「问哪一个」，优先展示。
        """
        head = f"[{self.status}] {self.name}  score={self.score:.2f}"
        lines = [head]
        if self.biz_name:
            lines.append(f"  业务名: {self.biz_name}")
        if self.synonyms:
            lines.append(f"  同义词: {_join(self.synonyms)}")
        if self.definition:
            lines.append(f"  口径: {self.definition}")
        if self.discriminator:
            lines.append(f"  判别: {self.discriminator}")
        if self.confusable_with:
            lines.append(f"  易混: {_join(self.confusable_with)}")
        if self.family_id:
            lines.append(f"  指标族: {self.family_id}")
        if self.expression:
            text = f"{self.expression.get('aggregator', '')}({self.expression.get('field', '')})"
            if self.expression.get("additive") is False:
                text += " [不可加]"
            lines.append(f"  度量: {text}")
        if self.default_filters:
            lines.append(f"  默认过滤: {self.default_filters}")
        if self.grain:
            lines.append(f"  粒度: {self.grain}")
        if self.dimensions:
            lines.append(f"  可下钻维度: {_join(self.dimensions)}")
        return "\n".join(lines)


@dataclass(frozen=True)
class TableHit:
    """表卡检索命中（search_tables / get_table_cards 归一化读出行）。"""

    datasource: str
    schema_name: str
    name: str
    status: str = "draft"
    business_desc: str = ""
    comment: str = ""  # 库内原始注释，business_desc 为空时的兜底含义
    grain: str = ""
    primary_key: tuple[str, ...] = ()
    row_estimate: int = 0
    tags: tuple[str, ...] = ()
    score: float | None = None
    id: int = 0

    @property
    def qualified_name(self) -> str:
        return f"{self.datasource}.{self.schema_name}.{self.name}"

    @classmethod
    def from_row(cls, row: dict[str, Any], datasource: str) -> TableHit:
        return cls(
            id=int(row.get("id") or 0),
            datasource=datasource,
            schema_name=str(row.get("schema_name") or ""),
            name=str(row.get("name") or ""),
            status=str(row.get("status") or "draft"),
            business_desc=str(row.get("business_desc") or ""),
            comment=str(row.get("comment") or ""),
            grain=str(row.get("grain") or ""),
            primary_key=MetricHit._str_tuple(row.get("primary_key")),
            row_estimate=int(row.get("row_estimate") or 0),
            tags=MetricHit._str_tuple(row.get("tags")),
            score=float(row["score"]) if row.get("score") is not None else None,
        )

    def to_card(self) -> str:
        """表卡（检索结果行）。行数估算等「可信度信号」必须随卡返回。"""
        head = f"[{self.status}] {self.qualified_name}"
        if self.score is not None:
            head += f"  score={self.score:.2f}"
        lines = [head]
        desc = (self.business_desc or self.comment).strip()
        if desc:
            lines.append(f"  含义: {desc}")
        if self.grain:
            lines.append(f"  粒度: {self.grain}")
        if self.primary_key:
            lines.append(f"  主键: {_join(self.primary_key)}")
        if self.row_estimate:
            lines.append(f"  行数估算: {self.row_estimate}")
        if self.tags:
            lines.append(f"  标签: {_join(self.tags)}")
        return "\n".join(lines)

    def to_detail(self, columns: list[ColumnHit]) -> str:
        """表详情：表卡 + 列清单（describe_table_card full 输出）。"""
        lines = [self.to_card()]
        if columns:
            lines.append("  列:")
            lines.extend(c.to_line() for c in columns)
        else:
            lines.append("  （列卡未采集）")
        return "\n".join(lines)


@dataclass(frozen=True)
class ColumnHit:
    """列卡读出行（get_columns；按 ordinal 排序由 SQL 完成，DTO 不承载序号）。"""

    name: str
    data_type: str = ""
    nullable: bool = True
    comment: str = ""
    business_desc: str = ""
    synonyms: tuple[str, ...] = ()
    is_pii: bool = False
    cardinality: int = 0
    sample_values: Any = None

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> ColumnHit:
        return cls(
            name=str(row.get("name") or ""),
            data_type=str(row.get("data_type") or ""),
            nullable=bool(row.get("nullable", True)),
            comment=str(row.get("comment") or ""),
            business_desc=str(row.get("business_desc") or ""),
            synonyms=MetricHit._str_tuple(row.get("synonyms")),
            is_pii=bool(row.get("is_pii")),
            cardinality=int(row.get("cardinality") or 0),
            sample_values=row.get("sample_values"),
        )

    def to_line(self) -> str:
        """列清单行：类型/约束/含义/敏感标记按需拼接，空字段不占位。"""
        parts = [f"- {self.name} {self.data_type}".strip()]
        if not self.nullable:
            parts.append("NOT NULL")
        if self.comment:
            parts.append(f"// {self.comment}")
        if self.business_desc:
            parts.append(f"[{self.business_desc}]")
        if self.synonyms:
            parts.append(f"同义词: {_join(self.synonyms)}")
        if self.is_pii:
            parts.append("PII")
        if self.cardinality:
            parts.append(f"基数≈{self.cardinality}")
        if self.sample_values:
            parts.append(f"样例: {self.sample_values}")
        return "  " + " ".join(parts)


@dataclass(frozen=True)
class VerifiedQueryHit:
    """已验证问答读出行（few-shot 写法参考）。"""

    question: str
    sql: str
    score: float | None = None
    result_summary: str = ""

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> VerifiedQueryHit:
        return cls(
            question=str(row.get("question") or ""),
            sql=str(row.get("sql") or ""),
            score=float(row["score"]) if row.get("score") is not None else None,
            result_summary=str(row.get("result_summary") or ""),
        )

    def to_text(self) -> str:
        head = "已验证示例"
        if self.score is not None:
            head += f"  score={self.score:.2f}"
        lines = [head, f"  Q: {self.question}", f"  SQL: {self.sql}"]
        if self.result_summary:
            lines.append(f"  结果: {self.result_summary}")
        return "\n".join(lines)


@dataclass(frozen=True)
class JoinStep:
    """JOIN 路径单步：两侧表名/列/关系类型/置信度。"""

    from_schema: str
    from_table: str
    from_columns: tuple[str, ...]
    to_schema: str
    to_table: str
    to_columns: tuple[str, ...]
    rel_type: str
    confidence: float
    verified: bool

    def to_line(self) -> str:
        return "  {fs}.{ft}.{fc} -> {ts}.{tt}.{tc}  [{rel}, 置信度 {conf:.2f}{verified}]".format(
            fs=self.from_schema,
            ft=self.from_table,
            fc=_join(self.from_columns),
            ts=self.to_schema,
            tt=self.to_table,
            tc=_join(self.to_columns),
            rel=self.rel_type,
            conf=self.confidence,
            verified=", 已确认" if self.verified else "",
        )


@dataclass(frozen=True)
class JoinPath:
    """两表间一条可走通的 JOIN 路径。"""

    hops: int
    steps: tuple[JoinStep, ...]

    def to_text(self, index: int) -> str:
        lines = [f"路径{index}（{self.hops} 跳）:"]
        lines.extend(step.to_line() for step in self.steps)
        return "\n".join(lines)


def format_join_paths(paths: list[JoinPath]) -> str:
    if not paths:
        return "（未找到已登记的表间关系；请先用 FK 或人工声明补充 meta_relation）"
    return "\n".join(p.to_text(i) for i, p in enumerate(paths, 1))


@dataclass(frozen=True)
class TableDetail:
    """describe_table 用例结果：成功=卡片/详情文本；失败=可自愈提示（工具层只做映射）。"""

    ok: bool
    text: str  # 给 LLM 的完整文本（表卡/详情或未登记/歧义提示）
    render: str = ""  # 前端渲染摘要（成功时有）
    table_ref: str = ""  # 成功时确定的 schema.table
