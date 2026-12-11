"""编译期元数据快照读取：一次性加载指标/列/已确认关系。

字段与形状严格对齐 metric_query 门禁消费方；关系只取 verified 边，排除 deprecated 卡片。
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from codegenx.ai_service.semantic.semantic_meta import ColumnCard, MetricCard, RelationEdge, SemanticMeta
from db.postgres.tables import semantic as m


async def load_meta(db: AsyncSession, datasource_id: int, datasource: str) -> SemanticMeta:
    """一次性加载单数据源的指标/列/已确认关系，构建编译器只读快照。"""
    metrics = (
        await db.scalars(
            select(m.MetaMetric)
            .where(m.MetaMetric.datasource_id == datasource_id, m.MetaMetric.status != "deprecated")
            .order_by(m.MetaMetric.id)
        )
    ).all()
    col_rows = (
        await db.execute(
            select(
                m.MetaColumn,
                m.MetaSchema.name.label("schema_name"),
                m.MetaTable.name.label("table_name"),
                m.MetaTable.primary_key,
                m.MetaTable.status.label("table_status"),
            )
            .join(m.MetaTable, m.MetaTable.id == m.MetaColumn.table_id)
            .join(m.MetaSchema, m.MetaSchema.id == m.MetaTable.schema_id)
            .where(m.MetaSchema.datasource_id == datasource_id, m.MetaTable.status != "deprecated")
            .order_by(m.MetaColumn.id)
        )
    ).all()
    ft = sa.orm.aliased(m.MetaTable)
    fs = sa.orm.aliased(m.MetaSchema)
    tt = sa.orm.aliased(m.MetaTable)
    ts = sa.orm.aliased(m.MetaSchema)
    rel_rows = (
        await db.execute(
            select(
                m.MetaRelation,
                ft.name.label("from_table"),
                fs.name.label("from_schema"),
                tt.name.label("to_table"),
                ts.name.label("to_schema"),
            )
            .join(ft, ft.id == m.MetaRelation.from_table_id)
            .join(fs, fs.id == ft.schema_id)
            .join(tt, tt.id == m.MetaRelation.to_table_id)
            .join(ts, ts.id == tt.schema_id)
            .where(
                m.MetaRelation.datasource_id == datasource_id,
                m.MetaRelation.verified.is_(True),
                ft.status != "deprecated",
                tt.status != "deprecated",
            )
            .order_by(m.MetaRelation.confidence.desc(), m.MetaRelation.id)
        )
    ).all()

    metric_cards = [
        MetricCard(
            id=int(x.id),
            name=x.name,
            expression=x.expression or {},
            default_filters=x.default_filters or "",
            default_time_field=x.default_time_field or "",
            dimensions=tuple(x.dimensions or ()),
            synonyms=tuple(x.synonyms or ()),
            status=x.status or "draft",
            definition=x.definition or "",
            semantic_binding=x.semantic_binding or "",
        )
        for x in metrics
    ]
    column_cards = [
        ColumnCard(
            id=int(col.id),
            table_id=int(col.table_id),
            schema=row.schema_name or "",
            table=row.table_name or "",
            name=col.name,
            data_type=col.data_type or "",
            ordinal=int(col.ordinal or 0),
            role=col.role or "unknown",
            default_agg=col.default_agg or "",
            value_domain=col.value_domain,
            synonyms=tuple(col.synonyms or ()),
            primary_key=tuple(row.primary_key or ()),
            table_status=row.table_status or "draft",
        )
        for (col, row) in ((r[0], r) for r in col_rows)
    ]
    relation_edges = [
        RelationEdge(
            id=int(rel.id),
            from_schema=row.from_schema or "",
            from_table=row.from_table or "",
            to_schema=row.to_schema or "",
            to_table=row.to_table or "",
            from_columns=tuple(rel.from_columns or ()),
            to_columns=tuple(rel.to_columns or ()),
            rel_type=rel.rel_type or "declared",
            confidence=float(rel.confidence or 0.0),
            verified=bool(rel.verified),
        )
        for (rel, row) in ((r[0], r) for r in rel_rows)
    ]
    return SemanticMeta(
        datasource=datasource,
        datasource_id=datasource_id,
        metrics=metric_cards,
        columns=column_cards,
        relations=relation_edges,
    )
