"""检索数据访问：PostgreSQL 真源 + pgvector 混合检索 + JOIN 路径递归 CTE。

数据访问分两类：
  - 简单查询（list_datasources / resolve_datasource）走 ORM（session_scope + 模型）；
  - 本模块其余保留裸 SQL（向量运算 / 相似度加权 / 递归 CTE，ORM 表达不清晰）：
    · 向量以文本参数传入再显式 ::vector 转换，避免 asyncpg 缺少 vector 类型编解码器；
    · 召回排除 deprecated，draft 可召回但打标并降权（verified +0.05）；
    · JOIN 路径在单个 datasource 内遍历，关系边按无向处理；
  - join 精简：meta_datasource 只用于 ds_id 解析，检索 SQL 一律以 s.datasource_id
    过滤、datasource 名由 resolve_datasource 在 Python 侧随行注入；JOIN 路径递归
    CTE 只回边 ID 序列，表/schema 名由 ORM 批量解析——递归分支零 join；
  - 出口一律 DTO（dto.py），渲染内聚在 DTO 方法，本模块不拼 prompt 文本。
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import select

from codegenx.ai_service.semantic.retrieval.dto import (
    ColumnHit,
    JoinPath,
    JoinStep,
    MetricHit,
    TableHit,
    VerifiedQueryHit,
)
from db.postgres.orm_session import session_scope
from db.postgres.postgres_client import fetch
from db.postgres.tables import semantic as m

SCHEMA = "semantic"


def _vector_text(vec: Iterable[float] | None) -> str:
    """把向量转成 pgvector 文本格式；None/空返回空串（调用方按关键词模式处理）。"""
    if not vec:
        return ""
    return "[" + ",".join(f"{float(x):.6f}" for x in vec) + "]"


async def list_datasources() -> list[dict]:
    """仅返回已启用的数据源（与 resolve_datasource 的 enabled 过滤口径一致，避免误提示）。"""
    async with session_scope() as db:
        rows = (
            await db.execute(
                select(m.MetaDatasource.id, m.MetaDatasource.name)
                .where(m.MetaDatasource.enabled.is_(True))
                .order_by(m.MetaDatasource.id)
            )
        ).all()
    return [{"id": r.id, "name": r.name} for r in rows]


async def resolve_datasource(name: str | None) -> tuple[int, str]:
    """按名称解析数据源；name 为空时要求全局唯一。

    失败抛 LookupError（工具层转成可读提示），不做静默兜底。
    """
    if name:
        async with session_scope() as db:
            row = (
                await db.execute(
                    select(m.MetaDatasource.id, m.MetaDatasource.name).where(
                        m.MetaDatasource.name == name, m.MetaDatasource.enabled.is_(True)
                    )
                )
            ).first()
        if row is None:
            known = ", ".join(d["name"] for d in await list_datasources()) or "无"
            raise LookupError(f"未知数据源 '{name}'（已注册：{known}）")
        return int(row.id), str(row.name)

    async with session_scope() as db:
        rows = (
            await db.execute(
                select(m.MetaDatasource.id, m.MetaDatasource.name)
                .where(m.MetaDatasource.enabled.is_(True))
                .order_by(m.MetaDatasource.id)
                .limit(2)
            )
        ).all()
    if not rows:
        raise LookupError("语义层暂无已注册数据源，请先执行 catalog 采集")
    if len(rows) > 1:
        known = ", ".join(str(r.name) for r in rows)
        raise LookupError(f"存在多个数据源（{known}），请显式指定 datasource")
    return int(rows[0].id), str(rows[0].name)


# ═══════════════════════════════════════════════════════════
# 检索
# ═══════════════════════════════════════════════════════════

_TABLE_SEARCH_SQL = f"""
WITH q AS (
  SELECT $1::text AS qt,
         CASE WHEN $2::text = '' THEN NULL ELSE $2::text::vector END AS qv,
         $3::bigint AS ds_id,
         $4::text AS domain,
         $5::float8 AS vec_w,
         $8::text AS schema_name
)
SELECT r.id, r.schema_name, r.name, r.business_desc, r.comment,
       r.grain, r.primary_key, r.row_estimate, r.tags, r.status, r.score
FROM (
  SELECT t.id, s.name AS schema_name, t.name, t.business_desc, t.comment,
         t.grain, t.primary_key, t.row_estimate, t.tags, t.status,
         CASE WHEN q.qv IS NULL
              THEN similarity(coalesce(t.name,'') || ' ' || coalesce(t.business_desc,''), q.qt)
              ELSE q.vec_w * (1 - (t.embedding <=> q.qv))
                   + (1 - q.vec_w) * similarity(coalesce(t.name,'') || ' ' || coalesce(t.business_desc,''), q.qt)
         END
         + CASE WHEN t.status = 'verified' THEN 0.05 ELSE 0 END AS score
  FROM {SCHEMA}.meta_table t
  JOIN {SCHEMA}.meta_schema s ON s.id = t.schema_id
  CROSS JOIN q
  WHERE t.status <> 'deprecated'
    AND s.datasource_id = q.ds_id
    AND (q.domain IS NULL OR s.domain = q.domain)
    AND (q.schema_name IS NULL OR s.name = q.schema_name)
    AND (q.qv IS NULL OR t.embedding IS NOT NULL)
) r
WHERE r.score >= $6::float8
ORDER BY r.score DESC
LIMIT $7::int
"""


async def search_tables(
    query: str,
    embedding: list[float] | None,
    *,
    datasource: str | None = None,
    schema: str | None = None,
    domain: str | None = None,
    top_k: int = 8,
    min_score: float = 0.25,
    vector_weight: float = 0.7,
) -> list[TableHit]:
    ds_id, ds_name = await resolve_datasource(datasource)
    rows = await fetch(
        _TABLE_SEARCH_SQL,
        query,
        _vector_text(embedding),
        ds_id,
        domain or None,
        float(vector_weight),
        float(min_score),
        int(top_k),
        schema or None,
    )
    return [TableHit.from_row(dict(r), datasource=ds_name) for r in rows]


_METRIC_SEARCH_SQL = f"""
WITH q AS (
  SELECT $1::text AS qt,
         CASE WHEN $2::text = '' THEN NULL ELSE $2::text::vector END AS qv,
         $3::bigint AS ds_id,
         $4::float8 AS vec_w,
         $7::text AS schema_name
)
SELECT r.id, r.name, r.biz_name, r.synonyms, r.definition, r.expression, r.default_filters,
       r.grain, r.dimensions, r.status, r.family_id, r.discriminator, r.confusable_with,
       r.examples, r.table_name, r.score
FROM (
  SELECT m.id, m.name, m.biz_name, m.synonyms, m.definition, m.expression, m.default_filters,
         m.grain, m.dimensions, m.status, m.family_id, m.discriminator, m.confusable_with,
         m.examples, m.table_name,
         CASE WHEN q.qv IS NULL
              THEN similarity(m.name || ' ' || array_to_string(m.synonyms,' ') || ' ' || coalesce(m.definition,''), q.qt)
              ELSE q.vec_w * (1 - (m.embedding <=> q.qv))
                   + (1 - q.vec_w) * similarity(m.name || ' ' || array_to_string(m.synonyms,' ') || ' ' || coalesce(m.definition,''), q.qt)
         END
         + CASE WHEN m.status = 'verified' THEN 0.05 ELSE 0 END AS score
  FROM {SCHEMA}.meta_metric m
  CROSS JOIN q
  WHERE m.status <> 'deprecated'
    AND m.datasource_id = q.ds_id
    AND (q.schema_name IS NULL OR m.schema_name = q.schema_name)
    AND (q.qv IS NULL OR m.embedding IS NOT NULL)
) r
WHERE r.score >= $5::float8
ORDER BY r.score DESC
LIMIT $6::int
"""


async def search_metrics(
    query: str,
    embedding: list[float] | None,
    *,
    datasource: str | None = None,
    schema: str | None = None,
    top_k: int = 5,
    min_score: float = 0.25,
    vector_weight: float = 0.7,
) -> list[MetricHit]:
    ds_id, _ = await resolve_datasource(datasource)
    rows = await fetch(
        _METRIC_SEARCH_SQL,
        query,
        _vector_text(embedding),
        ds_id,
        float(vector_weight),
        float(min_score),
        int(top_k),
        schema or None,
    )
    return [MetricHit.from_row(dict(r)) for r in rows]


_ALIAS_MATCH_SQL = f"""
SELECT m.id, m.name, m.biz_name, m.synonyms, m.definition, m.expression, m.default_filters,
       m.grain, m.dimensions, m.status, m.family_id, m.discriminator, m.confusable_with,
       m.examples, m.table_name
FROM {SCHEMA}.meta_metric m
WHERE m.datasource_id = $1
  AND m.status = 'verified'
  AND ($3::text IS NULL OR m.schema_name = $3)
  AND (
    lower(m.name) = ANY($2::text[])
    OR lower(coalesce(m.biz_name, '')) = ANY($2::text[])
    OR EXISTS (SELECT 1 FROM unnest(m.synonyms) AS syn WHERE lower(syn) = ANY($2::text[]))
  )
ORDER BY m.id
"""


async def search_metrics_alias_batch(
    names: list[str],
    *,
    datasource: str | None = None,
    schema: str | None = None,
) -> dict[str, list[MetricHit]]:
    """别名精确批量通道：name / biz_name / synonyms 与问题名全等（大小写不敏感），SQL 侧过滤。

    只取 verified 指标（未审核卡片的别名不作为强信号），空入参直接返回空映射；
    匹配在库内完成（lower + ANY），不整表捞回 Python 侧遍历。
    数据访问放检索 repo，业务判断（单命中直连 / 多命中冲突澄清）留给用例层。

    返回 {问题名: 命中指标列表}（score 恒为 1.0，未命中的问题名不出现在结果中）。
    """
    uniq = list(dict.fromkeys(str(n or "").strip() for n in names if str(n or "").strip()))
    if not uniq:
        return {}
    ds_id, _ = await resolve_datasource(datasource)
    keys = [n.lower() for n in uniq]
    rows = await fetch(_ALIAS_MATCH_SQL, ds_id, keys, schema or None)

    # 少量命中行 → Python 侧归位到具体问题名（沿用 lower 全等语义）
    out: dict[str, list[MetricHit]] = {n: [] for n in uniq}
    for r in rows:
        hit = MetricHit.from_row({**dict(r), "score": 1.0})
        hay = {str(r["name"]).lower(), str(r["biz_name"] or "").lower()}
        hay |= {str(s).lower() for s in (r["synonyms"] or [])}
        for n in uniq:
            if n.lower() in hay:
                out[n].append(hit)
                break  # 一行只归属第一个匹配的问题名（问题名已去重，正常互斥）
    return out


_VERIFIED_QUERY_SEARCH_SQL = f"""
WITH q AS (
  SELECT $1::text AS qt,
         CASE WHEN $2::text = '' THEN NULL ELSE $2::text::vector END AS qv,
         $3::bigint AS ds_id,
         $4::float8 AS vec_w
)
SELECT r.id, r.question, r.sql, r.result_summary, r.score
FROM (
  SELECT v.id, v.question, v.sql, v.result_summary,
         CASE WHEN q.qv IS NULL
              THEN similarity(v.question, q.qt)
              ELSE q.vec_w * (1 - (v.embedding <=> q.qv)) + (1 - q.vec_w) * similarity(v.question, q.qt)
         END AS score
  FROM {SCHEMA}.meta_verified_query v
  CROSS JOIN q
  WHERE v.datasource_id = q.ds_id
    AND (q.qv IS NULL OR v.embedding IS NOT NULL)
) r
WHERE r.score >= $5::float8
ORDER BY r.score DESC
LIMIT $6::int
"""


async def search_verified_queries(
    question: str,
    embedding: list[float] | None,
    *,
    datasource: str | None = None,
    top_k: int = 3,
    min_score: float = 0.25,
    vector_weight: float = 0.7,
) -> list[VerifiedQueryHit]:
    ds_id, _ = await resolve_datasource(datasource)
    rows = await fetch(
        _VERIFIED_QUERY_SEARCH_SQL,
        question,
        _vector_text(embedding),
        ds_id,
        float(vector_weight),
        float(min_score),
        int(top_k),
    )
    return [VerifiedQueryHit.from_row(dict(r)) for r in rows]


# ═══════════════════════════════════════════════════════════
# 表详情 / 关系路径
# ═══════════════════════════════════════════════════════════

# 表名直查：只 join meta_schema（schema 名过滤 + datasource 过滤都经它），
# datasource 名由 resolve_datasource 返回值注入，不再 join meta_datasource。
_TABLE_LOOKUP_SQL = f"""
SELECT t.id, s.name AS schema_name, t.name, t.comment, t.business_desc,
       t.grain, t.primary_key, t.row_estimate, t.tags, t.status
FROM {SCHEMA}.meta_table t
JOIN {SCHEMA}.meta_schema s ON s.id = t.schema_id
WHERE s.datasource_id = $1 AND t.name = $2
  AND ($3::text IS NULL OR s.name = $3)
  AND t.status <> 'deprecated'
ORDER BY (t.status = 'verified') DESC, t.id
"""

_COLUMNS_SQL = f"""
SELECT name, data_type, nullable, comment, business_desc, synonyms,
       is_pii, cardinality, sample_values
FROM {SCHEMA}.meta_column
WHERE table_id = $1
ORDER BY ordinal, name
"""


async def get_table_cards(
    datasource: str | None,
    table: str,
    schema: str | None = None,
) -> list[TableHit]:
    ds_id, ds_name = await resolve_datasource(datasource)
    rows = await fetch(_TABLE_LOOKUP_SQL, ds_id, table, schema or None)
    return [TableHit.from_row(dict(r), datasource=ds_name) for r in rows]


# 数据源（可选 schema）下已登记表清单：用于把"数据集名误当表名"的引用
# 转成可自愈的提示（列出该数据集的表），而不是冷冰冰的"未登记"。
_TABLES_IN_DATASOURCE_SQL = f"""
SELECT t.id, s.name AS schema_name, t.name, t.comment, t.business_desc,
       t.grain, t.primary_key, t.row_estimate, t.tags, t.status
FROM {SCHEMA}.meta_table t
JOIN {SCHEMA}.meta_schema s ON s.id = t.schema_id
WHERE s.datasource_id = $1
  AND ($2::text IS NULL OR s.name = $2)
  AND t.status <> 'deprecated'
ORDER BY s.name, t.name
"""


async def list_schema_tables(
    datasource: str | None,
    schema: str | None = None,
) -> list[TableHit]:
    ds_id, ds_name = await resolve_datasource(datasource)
    rows = await fetch(_TABLES_IN_DATASOURCE_SQL, ds_id, schema or None)
    return [TableHit.from_row(dict(r), datasource=ds_name) for r in rows]


async def get_columns(table_id: int) -> list[ColumnHit]:
    rows = await fetch(_COLUMNS_SQL, table_id)
    return [ColumnHit.from_row(dict(r)) for r in rows]


# JOIN 路径：递归 CTE 只回边 ID 序列（递归分支零 join，表名不进递归），
# 起点按表名/schema 过滤展开，终点子查询收口；边详情由 ORM 批量解析。
_JOIN_PATH_SQL = f"""
WITH RECURSIVE walk AS (
  SELECT r.from_table_id AS src,
         r.to_table_id   AS dst,
         ARRAY[r.from_table_id, r.to_table_id] AS path,
         ARRAY[r.id] AS edges,
         1 AS hops
  FROM {SCHEMA}.meta_relation r
  WHERE r.datasource_id = $1
    AND r.from_table_id IN (
      SELECT t.id FROM {SCHEMA}.meta_table t
      JOIN {SCHEMA}.meta_schema s ON s.id = t.schema_id
      WHERE s.datasource_id = $1 AND t.name = $2
        AND ($3::text IS NULL OR s.name = $3)
        AND t.status <> 'deprecated')
  UNION ALL
  SELECT w.src,
         CASE WHEN r.from_table_id = w.dst THEN r.to_table_id ELSE r.from_table_id END AS dst,
         w.path || CASE WHEN r.from_table_id = w.dst THEN r.to_table_id ELSE r.from_table_id END,
         w.edges || r.id,
         w.hops + 1
  FROM walk w
  JOIN {SCHEMA}.meta_relation r
    ON r.datasource_id = $1
   AND (r.from_table_id = w.dst OR r.to_table_id = w.dst)
  WHERE w.hops < $4::int
    AND NOT (CASE WHEN r.from_table_id = w.dst THEN r.to_table_id ELSE r.from_table_id END) = ANY(w.path)
)
SELECT w.edges, w.hops
FROM walk w
WHERE w.dst IN (
  SELECT t.id FROM {SCHEMA}.meta_table t
  JOIN {SCHEMA}.meta_schema s ON s.id = t.schema_id
  WHERE s.datasource_id = $1 AND t.name = $5
    AND ($6::text IS NULL OR s.name = $6)
    AND t.status <> 'deprecated')
ORDER BY w.hops ASC
LIMIT 3
"""


def _split_qualified(ref: str) -> tuple[str | None, str]:
    """把 'schema.table' 拆成 (schema, table)；无 schema 时返回 (None, ref)。"""
    ref = (ref or "").strip()
    if "." in ref:
        schema, table = ref.rsplit(".", 1)
        return schema or None, table
    return None, ref


async def find_join_path(
    datasource: str | None,
    from_table: str,
    to_table: str,
    *,
    max_hops: int = 3,
) -> list[JoinPath]:
    ds_id, _ = await resolve_datasource(datasource)
    from_schema, from_name = _split_qualified(from_table)
    to_schema, to_name = _split_qualified(to_table)
    rows = await fetch(
        _JOIN_PATH_SQL,
        ds_id,
        from_name,
        from_schema,
        int(max_hops),
        to_name,
        to_schema,
    )
    if not rows:
        return []

    # 边详情与表/schema 名一次批量解析（递归结果只有边 ID 序列）
    edge_ids = sorted({int(e) for row in rows for e in (row["edges"] or [])})
    async with session_scope() as db:
        rels = (
            await db.execute(select(m.MetaRelation).where(m.MetaRelation.id.in_(edge_ids)))
        ).scalars().all()
        relmap = {int(r.id): r for r in rels}
        table_ids = {int(r.from_table_id) for r in rels} | {int(r.to_table_id) for r in rels}
        trows = (
            await db.execute(
                select(
                    m.MetaTable.id,
                    m.MetaTable.name.label("tname"),
                    m.MetaSchema.name.label("sname"),
                )
                .join(m.MetaSchema, m.MetaSchema.id == m.MetaTable.schema_id)
                .where(m.MetaTable.id.in_(table_ids))
            )
        ).all()
    tmap = {int(r.id): (str(r.sname), str(r.tname)) for r in trows}

    def _step(rel_id: int) -> JoinStep:
        rel = relmap[rel_id]
        fs, ft = tmap.get(int(rel.from_table_id), ("", ""))
        ts, tt = tmap.get(int(rel.to_table_id), ("", ""))
        return JoinStep(
            from_schema=fs,
            from_table=ft,
            from_columns=tuple(rel.from_columns or ()),
            to_schema=ts,
            to_table=tt,
            to_columns=tuple(rel.to_columns or ()),
            rel_type=str(rel.rel_type),
            confidence=float(rel.confidence),
            verified=bool(rel.verified),
        )

    return [JoinPath(hops=int(row["hops"]), steps=tuple(_step(int(e)) for e in (row["edges"] or []))) for row in rows]
