"""检索数据访问：PostgreSQL 真源 + pgvector 混合检索 + JOIN 路径递归 CTE。

数据访问分两类：
  - 简单查询（list_datasources / resolve_datasource）走 ORM（session_scope + 模型）；
  - 本模块其余保留裸 SQL（向量运算 / 相似度加权 / 递归 CTE / jsonb 聚合，ORM 表达不清晰）：
    · 向量以文本参数传入再显式 ::vector 转换，避免 asyncpg 缺少 vector 类型编解码器；
    · 召回排除 deprecated，draft 可召回但打标并降权（verified +0.05）；
    · JOIN 路径在单个 datasource 内遍历，关系边按无向处理；
  - 只做数据访问，不做 prompt 拼装（见 retrieval_service.py）。
"""

from __future__ import annotations

import json
from collections.abc import Iterable

from sqlalchemy import select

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
         $5::float8 AS vec_w
)
SELECT r.id, r.datasource, r.schema_name, r.name, r.comment, r.business_desc,
       r.grain, r.primary_key, r.row_estimate, r.tags, r.status, r.score
FROM (
  SELECT t.id, d.name AS datasource, s.name AS schema_name, t.name, t.comment,
         t.business_desc, t.grain, t.primary_key, t.row_estimate, t.tags, t.status,
         CASE WHEN q.qv IS NULL
              THEN similarity(coalesce(t.name,'') || ' ' || coalesce(t.business_desc,''), q.qt)
              ELSE q.vec_w * (1 - (t.embedding <=> q.qv))
                   + (1 - q.vec_w) * similarity(coalesce(t.name,'') || ' ' || coalesce(t.business_desc,''), q.qt)
         END
         + CASE WHEN t.status = 'verified' THEN 0.05 ELSE 0 END AS score
  FROM {SCHEMA}.meta_table t
  JOIN {SCHEMA}.meta_schema s ON s.id = t.schema_id
  JOIN {SCHEMA}.meta_datasource d ON d.id = s.datasource_id
  CROSS JOIN q
  WHERE t.status <> 'deprecated'
    AND d.id = q.ds_id
    AND (q.domain IS NULL OR s.domain = q.domain)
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
    domain: str | None = None,
    top_k: int = 8,
    min_score: float = 0.25,
    vector_weight: float = 0.7,
) -> list[dict]:
    ds_id, _ = await resolve_datasource(datasource)
    rows = await fetch(
        _TABLE_SEARCH_SQL,
        query,
        _vector_text(embedding),
        ds_id,
        domain or None,
        float(vector_weight),
        float(min_score),
        int(top_k),
    )
    return [dict(r) for r in rows]


_METRIC_SEARCH_SQL = f"""
WITH q AS (
  SELECT $1::text AS qt,
         CASE WHEN $2::text = '' THEN NULL ELSE $2::text::vector END AS qv,
         $3::bigint AS ds_id,
         $4::float8 AS vec_w
)
SELECT r.id, r.name, r.synonyms, r.definition, r.expression, r.default_filters,
       r.grain, r.dimensions, r.status, r.score
FROM (
  SELECT m.id, m.name, m.synonyms, m.definition, m.expression, m.default_filters,
         m.grain, m.dimensions, m.status,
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
    top_k: int = 5,
    min_score: float = 0.25,
    vector_weight: float = 0.7,
) -> list[dict]:
    ds_id, _ = await resolve_datasource(datasource)
    rows = await fetch(
        _METRIC_SEARCH_SQL,
        query,
        _vector_text(embedding),
        ds_id,
        float(vector_weight),
        float(min_score),
        int(top_k),
    )
    return [dict(r) for r in rows]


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
) -> list[dict]:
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
    return [dict(r) for r in rows]


# ═══════════════════════════════════════════════════════════
# 表详情 / 关系路径
# ═══════════════════════════════════════════════════════════

_TABLE_LOOKUP_SQL = f"""
SELECT t.id, d.name AS datasource, s.name AS schema_name, t.name, t.comment,
       t.business_desc, t.grain, t.primary_key, t.row_estimate, t.tags, t.status
FROM {SCHEMA}.meta_table t
JOIN {SCHEMA}.meta_schema s ON s.id = t.schema_id
JOIN {SCHEMA}.meta_datasource d ON d.id = s.datasource_id
WHERE d.id = $1 AND t.name = $2
  AND ($3::text IS NULL OR s.name = $3)
  AND t.status <> 'deprecated'
ORDER BY (t.status = 'verified') DESC, t.id
"""

_COLUMNS_SQL = f"""
SELECT name, ordinal, data_type, nullable, comment, business_desc, synonyms,
       is_pii, cardinality, sample_values
FROM {SCHEMA}.meta_column
WHERE table_id = $1
ORDER BY ordinal, name
"""


async def get_table_cards(
    datasource: str | None,
    table: str,
    schema: str | None = None,
) -> list[dict]:
    ds_id, _ = await resolve_datasource(datasource)
    rows = await fetch(_TABLE_LOOKUP_SQL, ds_id, table, schema or None)
    return [dict(r) for r in rows]


async def get_columns(table_id: int) -> list[dict]:
    rows = await fetch(_COLUMNS_SQL, table_id)
    return [dict(r) for r in rows]


_JOIN_PATH_SQL = f"""
WITH RECURSIVE walk AS (
  SELECT r.from_table_id AS src,
         r.to_table_id   AS dst,
         ARRAY[r.from_table_id, r.to_table_id] AS path,
         1 AS hops,
         jsonb_build_array(jsonb_build_object(
           'from_table', ft.name, 'from_schema', fs.name,
           'to_table', tt.name, 'to_schema', ts.name,
           'from_columns', r.from_columns, 'to_columns', r.to_columns,
           'rel_type', r.rel_type, 'confidence', r.confidence, 'verified', r.verified
         )) AS steps
  FROM {SCHEMA}.meta_relation r
  JOIN {SCHEMA}.meta_table ft ON ft.id = r.from_table_id
  JOIN {SCHEMA}.meta_schema fs ON fs.id = ft.schema_id
  JOIN {SCHEMA}.meta_table tt ON tt.id = r.to_table_id
  JOIN {SCHEMA}.meta_schema ts ON ts.id = tt.schema_id
  WHERE r.datasource_id = $1
    AND ft.name = $2
    AND ($3::text IS NULL OR fs.name = $3)
  UNION ALL
  SELECT w.src,
         CASE WHEN r.from_table_id = w.dst THEN r.to_table_id ELSE r.from_table_id END AS dst,
         w.path || CASE WHEN r.from_table_id = w.dst THEN r.to_table_id ELSE r.from_table_id END,
         w.hops + 1,
         w.steps || jsonb_build_array(jsonb_build_object(
           'from_table', ft.name, 'from_schema', fs.name,
           'to_table', tt.name, 'to_schema', ts.name,
           'from_columns', r.from_columns, 'to_columns', r.to_columns,
           'rel_type', r.rel_type, 'confidence', r.confidence, 'verified', r.verified
         ))
  FROM walk w
  JOIN {SCHEMA}.meta_relation r
    ON r.datasource_id = $1
   AND (r.from_table_id = w.dst OR r.to_table_id = w.dst)
  JOIN {SCHEMA}.meta_table ft ON ft.id = r.from_table_id
  JOIN {SCHEMA}.meta_schema fs ON fs.id = ft.schema_id
  JOIN {SCHEMA}.meta_table tt ON tt.id = r.to_table_id
  JOIN {SCHEMA}.meta_schema ts ON ts.id = tt.schema_id
  WHERE w.hops < $6::int
    AND NOT (CASE WHEN r.from_table_id = w.dst THEN r.to_table_id ELSE r.from_table_id END) = ANY(w.path)
)
SELECT w.steps, w.hops
FROM walk w
WHERE w.dst IN (
  SELECT t.id
  FROM {SCHEMA}.meta_table t
  JOIN {SCHEMA}.meta_schema s ON s.id = t.schema_id
  WHERE t.name = $4
    AND s.datasource_id = $1
    AND ($5::text IS NULL OR s.name = $5)
)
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
) -> list[dict]:
    ds_id, _ = await resolve_datasource(datasource)
    from_schema, from_name = _split_qualified(from_table)
    to_schema, to_name = _split_qualified(to_table)
    rows = await fetch(
        _JOIN_PATH_SQL,
        ds_id,
        from_name,
        from_schema,
        to_name,
        to_schema,
        int(max_hops),
    )
    # asyncpg 默认把 jsonb 解码为 str，这里统一转成结构化 steps
    result = []
    for row in rows:
        item = dict(row)
        if isinstance(item.get("steps"), str):
            item["steps"] = json.loads(item["steps"])
        result.append(item)
    return result
