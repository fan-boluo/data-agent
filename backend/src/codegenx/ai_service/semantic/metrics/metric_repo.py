"""指标卡数据访问：管理端列表与写入（全 ORM）。

不抛业务错误码、不做权限判断；查不到返回 None，写操作返回是否命中，唯一键判重交由 service。
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from codegenx.ai_service.semantic.metrics.metric_binding import compute_semantic_binding, metric_definition
from codegenx.ai_service.semantic.metrics.metric_dto import MetricDTO
from codegenx.ai_service.semantic.semantic_meta import MetricCard
from db.postgres.tables import semantic as m


async def list_metrics(db: AsyncSession, datasource_id: int, schema: str = "") -> list[m.MetaMetric]:
    """指标卡列表：已审核优先，全部状态均返回；schema 为空表示该仓库全部。"""
    stmt = select(m.MetaMetric).where(m.MetaMetric.datasource_id == datasource_id)
    if schema:
        stmt = stmt.where(m.MetaMetric.schema_name == schema)
    rows = (
        await db.scalars(
            stmt.order_by(
                sa.case((m.MetaMetric.status == "verified", 0), else_=1),
                m.MetaMetric.id,
            )
        )
    ).all()
    return list(rows)


async def get_metric(db: AsyncSession, metric_id: int) -> m.MetaMetric | None:
    return await db.get(m.MetaMetric, metric_id)


async def metric_name_exists(db: AsyncSession, datasource_id: int, name: str, exclude_id: int | None = None) -> bool:
    stmt = (
        select(sa.func.count())
        .select_from(m.MetaMetric)
        .where(m.MetaMetric.datasource_id == datasource_id, m.MetaMetric.name == name)
    )
    if exclude_id is not None:
        stmt = stmt.where(m.MetaMetric.id != exclude_id)
    return bool(await db.scalar(stmt))


# 可由 DTO 覆盖的字段（与《指标卡录入模板.json》对齐）；version/semantic_binding 除外
_MUTABLE_FIELDS: tuple[str, ...] = (
    "name",
    "biz_name",
    "schema_name",
    "table_name",
    "grain",
    "expression",
    "formula",
    "synonyms",
    "definition",
    "default_filters",
    "default_time_field",
    "dimensions",
    "family_id",
    "discriminator",
    "confusable_with",
    "examples",
    "source_type",
    "is_additive",
    "unit",
    "output_format",
    "effective_from",
    "owner",
    "status",
)

# 参与 embedding 的字段：这些字段变更需重算向量（embedding 不算口径变更，不 bump version）
_EMBEDDING_FIELDS: tuple[str, ...] = ("name", "biz_name", "synonyms", "definition")


def metric_embed_text(entity: Any) -> str:
    """指标向量化输入文本：name + biz_name + synonyms + definition。

    与召回 trigram 通道的拼接口径一致（retrieval_repo._METRIC_SEARCH_SQL 的
    name || ' ' || synonyms || ' ' || definition，另补 biz_name 中文业务名）。
    """
    parts = [
        str(getattr(entity, "name", "") or ""),
        str(getattr(entity, "biz_name", "") or ""),
        " ".join(str(s) for s in (getattr(entity, "synonyms", None) or [])),
        str(getattr(entity, "definition", "") or ""),
    ]
    return " ".join(part for part in (p.strip() for p in parts) if part)


async def apply_embedding(entity: Any) -> None:
    """为指标卡计算并写入 embedding；失败降级不阻断登记（向量可由回填脚本后补）。"""
    text = metric_embed_text(entity)
    if not text:
        return
    try:
        from codegenx.ai_service.llm.embedding import get_embedding_client

        entity.embedding = (await get_embedding_client().embed_texts([text]))[0]
    except Exception as exc:  # noqa: BLE001 - 向量化失败不阻断登记
        from shared import log

        log.warning("指标 [{}] embedding 计算失败（登记继续，待回填）: {}", getattr(entity, "name", "?"), exc)


async def insert_metric(db: AsyncSession, datasource_id: int, data: MetricDTO) -> int:
    entity = m.MetaMetric(
        datasource_id=datasource_id,
        name=data.name or "",
        biz_name=data.biz_name or "",
        schema_name=data.schema_name or "",
        table_name=data.table_name or "",
        grain=data.grain or "",
        # 派生指标 expression 为空；结构化度量不是 SQL 文本
        expression=data.expression or {},
        formula=data.formula,
        synonyms=data.synonyms or [],
        definition=data.definition or "",
        default_filters=data.default_filters or "",
        default_time_field=data.default_time_field or "",
        dimensions=data.dimensions or [],
        family_id=data.family_id or "",
        discriminator=data.discriminator or "",
        confusable_with=data.confusable_with or [],
        examples=data.examples or [],
        source_type=data.source_type or "t1",
        is_additive=data.is_additive if data.is_additive is not None else True,
        unit=data.unit or "",
        output_format=data.output_format or "",
        effective_from=data.effective_from,
        owner=data.owner or "",
        status=data.status or "draft",
    )
    entity.semantic_binding = compute_semantic_binding(metric_definition(entity))
    await apply_embedding(entity)
    db.add(entity)
    await db.flush()
    return int(entity.id)


async def update_metric(db: AsyncSession, metric_id: int, data: MetricDTO) -> bool:
    """按 DTO 中非 None 字段做部分更新；口径变更版本自增并重算 semantic_binding。"""
    entity = await get_metric(db, metric_id)
    if entity is None:
        return False
    updates: dict[str, object] = {
        key: value for key, value in ((key, getattr(data, key)) for key in _MUTABLE_FIELDS) if value is not None
    }
    if not updates:
        return True
    for key, value in updates.items():
        setattr(entity, key, value)
    entity.semantic_binding = compute_semantic_binding(metric_definition(entity))
    if any(key in _EMBEDDING_FIELDS for key in updates):
        await apply_embedding(entity)  # 向量相关字段变了才重算；不算口径变更不 bump version
    entity.version = int(entity.version or 1) + 1
    entity.updated_at = sa.func.now()  # type: ignore[assignment]
    await db.flush()
    return True


# ═══════════════════════════════════════════════════════════
# 编译期定向读取（从 snapshot_repo 迁入，按 name 命中，不拉全量）
# ═══════════════════════════════════════════════════════════


def _card(x: m.MetaMetric) -> MetricCard:
    """MetaMetric ORM 行 → MetricCard 快照（编译期形状，与 gates 消费方对齐）。"""
    return MetricCard(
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
        biz_name=x.biz_name or "",
        family_id=x.family_id or "",
        discriminator=x.discriminator or "",
        confusable_with=tuple(x.confusable_with or ()),
        examples=tuple(x.examples or ()),
        table_name=x.table_name or "",
        formula=x.formula if isinstance(x.formula, dict) and x.formula else None,
        is_additive=bool(x.is_additive) if x.is_additive is not None else True,
        effective_from=x.effective_from,
        output_format=x.output_format or "",
        unit=x.unit or "",
    )


def _active_stmt():
    return select(m.MetaMetric).where(m.MetaMetric.status != "deprecated")


async def match_by_name(db: AsyncSession, datasource_id: int, name: str) -> list[MetricCard]:
    """按指标名/synonym 精确匹配（大小写不敏感），verified 优先。

    两步定向查询：先按 name 命中，未命中才按 synonym 命中，均带 datasource 与状态过滤。
    """
    key = str(name or "").strip().lower()
    if not key:
        return []
    base = _active_stmt().where(
        m.MetaMetric.datasource_id == datasource_id,
        sa.func.lower(m.MetaMetric.name) == key,
    )
    exact = (
        await db.scalars(base.order_by(sa.case((m.MetaMetric.status == "verified", 0), else_=1), m.MetaMetric.id))
    ).all()
    if exact:
        return [_card(x) for x in exact]

    syn_exists = sa.text(
        "EXISTS (SELECT 1 FROM unnest(semantic.meta_metric.synonyms) AS u(arr) WHERE lower(u.arr) = :syn_match)"
    ).bindparams(syn_match=key)
    synonym_rows = (
        await db.scalars(
            _active_stmt()
            .where(m.MetaMetric.datasource_id == datasource_id, syn_exists)
            .order_by(sa.case((m.MetaMetric.status == "verified", 0), else_=1), m.MetaMetric.id)
        )
    ).all()
    return [_card(x) for x in synonym_rows]


async def list_names(db: AsyncSession, datasource_id: int, verified_only: bool = False) -> list[str]:
    """指标候选名（歧义提示）：默认全部非废弃，verified_only 仅已审核。"""
    stmt = select(m.MetaMetric.name).where(
        m.MetaMetric.datasource_id == datasource_id, m.MetaMetric.status != "deprecated"
    )
    if verified_only:
        stmt = stmt.where(m.MetaMetric.status == "verified")
    rows = await db.execute(stmt)
    return [str(r.name) for r in rows.all() if r.name]


async def load_cards(
    db: AsyncSession, datasource_id: int, names: list[str] | None = None
) -> list[MetricCard]:
    """定向加载指标卡（可按名字过滤）：G12 列口径推导 / additive 登记等用途。"""
    stmt = _active_stmt().where(m.MetaMetric.datasource_id == datasource_id)
    if names:
        stmt = stmt.where(m.MetaMetric.name.in_([str(n) for n in names]))
    metrics = (await db.scalars(stmt.order_by(m.MetaMetric.id))).all()
    return [_card(x) for x in metrics]


async def load_bindings(db: AsyncSession, datasource_id: int) -> dict[str, str]:
    """只加载 {指标名: semantic_binding}：执行期口径版本失效校验用途。"""
    rows = await db.execute(
        select(m.MetaMetric.name, m.MetaMetric.semantic_binding).where(
            m.MetaMetric.datasource_id == datasource_id, m.MetaMetric.status != "deprecated"
        )
    )
    return {str(name or ""): str(binding or "") for name, binding in rows.all() if name}
