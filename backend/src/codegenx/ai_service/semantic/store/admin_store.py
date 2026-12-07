"""语义层管理端数据访问：数据源概览 / 表列标注 / 指标卡 / 关系边。

只做数据访问与就绪判定：
  - 人工标注字段（role / value_domain / default_time_field 等）直接 UPDATE，
    采集侧 upsert 只覆盖结构列，不会冲掉标注；
  - 可更新列走白名单拼 SET，标识符不来自请求；
  - 就绪等级对应 docs/问答设计.md 附录 A.3（L0-L2 可自动判定）。
"""

from __future__ import annotations

import json
from typing import Any

from codegenx.ai_service.semantic.store import pg_store
from db.postgres.postgres_client import fetch, fetchrow

SCHEMA = "semantic"

# 枚举白名单（与 DDL 的 CHECK 约束保持一致）
COLUMN_ROLES = ("unknown", "dimension", "measure", "time", "key")
STATUSES = ("draft", "verified", "deprecated")

# 可更新列：api 字段 → 物理列（固定映射，避免拼接用户输入）
_TABLE_FIELDS = {"comment": "comment", "business_desc": "business_desc", "status": "status"}
_COLUMN_FIELDS = {
    "business_desc": "business_desc",
    "synonyms": "synonyms",
    "role": "role",
    "default_agg": "default_agg",
    "value_domain": "value_domain",
}
_METRIC_FIELDS = {
    "name": "name",
    "synonyms": "synonyms",
    "definition": "definition",
    "expression": "expression",
    "default_filters": "default_filters",
    "default_time_field": "default_time_field",
    "grain": "grain",
    "dimensions": "dimensions",
    "status": "status",
    "schema_name": "schema_name",
}


def _json_value(value: Any) -> Any:
    """asyncpg 未注册 jsonb 编解码器时返回字符串，这里统一还原。"""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


# ═══════════════════════════════════════════════════════════
# 数据源概览与就绪
# ═══════════════════════════════════════════════════════════

_OVERVIEW_SQL = f"""
SELECT d.id, d.name, d.dialect, d.description, d.enabled,
       (SELECT count(*) FROM {SCHEMA}.meta_schema s
                         JOIN {SCHEMA}.meta_table t ON t.schema_id = s.id
        WHERE s.datasource_id = d.id AND t.status <> 'deprecated') AS table_total,
       (SELECT count(*) FROM {SCHEMA}.meta_schema s
                         JOIN {SCHEMA}.meta_table t ON t.schema_id = s.id
        WHERE s.datasource_id = d.id AND t.status = 'verified') AS table_verified,
       (SELECT count(*) FROM {SCHEMA}.meta_schema s
                         JOIN {SCHEMA}.meta_table t ON t.schema_id = s.id
                         JOIN {SCHEMA}.meta_column c ON c.table_id = t.id
        WHERE s.datasource_id = d.id AND t.status <> 'deprecated'
          AND c.role <> 'unknown') AS column_annotated,
       (SELECT count(*) FROM {SCHEMA}.meta_schema s
                         JOIN {SCHEMA}.meta_table t ON t.schema_id = s.id
                         JOIN {SCHEMA}.meta_column c ON c.table_id = t.id
        WHERE s.datasource_id = d.id AND t.status <> 'deprecated'
          AND c.role = 'dimension') AS dimension_columns,
       (SELECT count(*) FROM {SCHEMA}.meta_schema s
                         JOIN {SCHEMA}.meta_table t ON t.schema_id = s.id
                         JOIN {SCHEMA}.meta_column c ON c.table_id = t.id
        WHERE s.datasource_id = d.id AND t.status <> 'deprecated'
          AND c.role = 'time') AS time_columns,
       (SELECT count(*) FROM {SCHEMA}.meta_metric m
        WHERE m.datasource_id = d.id AND m.status <> 'deprecated') AS metric_total,
       (SELECT count(*) FROM {SCHEMA}.meta_metric m
        WHERE m.datasource_id = d.id AND m.status = 'verified') AS metric_verified,
       (SELECT count(*) FROM {SCHEMA}.meta_metric m
        WHERE m.datasource_id = d.id AND m.status = 'verified'
          AND m.default_time_field = '') AS metric_missing_time,
       (SELECT count(*) FROM {SCHEMA}.meta_relation r
        WHERE r.datasource_id = d.id) AS relation_total,
       (SELECT count(*) FROM {SCHEMA}.meta_relation r
        WHERE r.datasource_id = d.id AND r.verified) AS relation_verified,
       -- 最近采集时间：采集会刷新表卡 updated_at，取最大值近似
       (SELECT max(t.updated_at) FROM {SCHEMA}.meta_schema s
                         JOIN {SCHEMA}.meta_table t ON t.schema_id = s.id
        WHERE s.datasource_id = d.id) AS last_crawl_at
FROM {SCHEMA}.meta_datasource d
ORDER BY d.id
"""


def _readiness(row: dict) -> dict:
    """按 A.3 判定就绪等级，并列出影响能力的具体缺口。"""
    gaps: list[str] = []
    if int(row["table_verified"]) == 0:
        level, label = "L0", "仅 raw SQL"
        gaps.append("无已审核表：明细查询也不可用")
    elif int(row["metric_verified"]) == 0:
        level, label = "L1", "可明细"
        gaps.append("无已审核指标卡：只能查明细，不能聚合")
    else:
        level, label = "L2", "可聚合/分组/JOIN"
        if int(row["metric_missing_time"]) > 0:
            gaps.append(f"{row['metric_missing_time']} 个已审核指标缺默认时间字段（时间问句需澄清）")
        if int(row["dimension_columns"]) == 0:
            gaps.append("未标注维度列（role=dimension），无法分组/下钻")
        if int(row["time_columns"]) == 0:
            gaps.append("未标注时间列（role=time），无法应用时间过滤")
        if int(row["relation_total"]) == 0:
            gaps.append("无关系边，仅支持单表查询")
        elif int(row["relation_verified"]) == 0:
            gaps.append("关系边均未验证，多表查询不可用")
    return {"level": level, "label": label, "gaps": gaps}


async def list_datasource_overview() -> list[dict]:
    """数据源列表 + 计数 + 就绪等级（管理端首屏）。"""
    rows = await fetch(_OVERVIEW_SQL)
    result = []
    for row in rows:
        item = dict(row)
        item["readiness"] = _readiness(item)
        result.append(item)
    return result


async def get_datasource(datasource_id: int) -> dict | None:
    row = await fetchrow(
        f"SELECT id, name, dialect, dsn_secret_ref, description, enabled FROM {SCHEMA}.meta_datasource WHERE id = $1",
        datasource_id,
    )
    return dict(row) if row else None


# ═══════════════════════════════════════════════════════════
# 表与列
# ═══════════════════════════════════════════════════════════

_TABLES_SQL = f"""
SELECT t.id, s.name AS schema_name, t.name, t.comment, t.business_desc,
       t.row_estimate, t.primary_key, t.status,
       (SELECT count(*) FROM {SCHEMA}.meta_column c WHERE c.table_id = t.id) AS column_total,
       (SELECT count(*) FROM {SCHEMA}.meta_column c
        WHERE c.table_id = t.id AND c.role <> 'unknown') AS column_annotated
FROM {SCHEMA}.meta_table t
JOIN {SCHEMA}.meta_schema s ON s.id = t.schema_id
WHERE s.datasource_id = $1
  AND ($2::text = '' OR t.name ILIKE '%' || $2 || '%' OR t.comment ILIKE '%' || $2 || '%')
  AND ($3::text = '' OR s.name = $3)
  AND ($4::text = '' OR t.status = $4)
ORDER BY (t.status = 'verified') DESC, s.name, t.name
"""


async def list_tables(
    datasource_id: int,
    keyword: str = "",
    schema: str = "",
    status: str = "",
) -> list[dict]:
    rows = await fetch(
        _TABLES_SQL,
        datasource_id,
        keyword.strip(),
        schema.strip(),
        status.strip(),
    )
    return [dict(r) for r in rows]


_SCHEMAS_SQL = f"""
SELECT s.id, s.name,
       (SELECT count(*) FROM {SCHEMA}.meta_table t
        WHERE t.schema_id = s.id AND t.status <> 'deprecated') AS table_total
FROM {SCHEMA}.meta_schema s
WHERE s.datasource_id = $1
ORDER BY s.name
"""


async def list_schemas(datasource_id: int) -> list[dict]:
    """数据源下的 schema 清单：表列表筛选用。"""
    rows = await fetch(_SCHEMAS_SQL, datasource_id)
    return [dict(r) for r in rows]


_TABLE_COLUMNS_SQL = f"""
SELECT c.id, c.name, c.ordinal, c.data_type, c.nullable, c.comment, c.business_desc,
       c.synonyms, c.role, c.default_agg, c.value_domain, c.is_pii,
       t.name AS table_name, s.name AS schema_name
FROM {SCHEMA}.meta_column c
JOIN {SCHEMA}.meta_table t ON t.id = c.table_id
JOIN {SCHEMA}.meta_schema s ON s.id = t.schema_id
WHERE c.table_id = $1
ORDER BY c.ordinal, c.name
"""


async def list_table_columns(table_id: int) -> list[dict]:
    rows = await fetch(_TABLE_COLUMNS_SQL, table_id)
    result = []
    for row in rows:
        item = dict(row)
        item["value_domain"] = _json_value(item.get("value_domain"))
        result.append(item)
    return result


_DATASOURCE_COLUMNS_SQL = f"""
SELECT c.id, c.name, c.data_type, c.role, c.default_agg,
       s.name AS schema_name, t.name AS table_name
FROM {SCHEMA}.meta_column c
JOIN {SCHEMA}.meta_table t ON t.id = c.table_id
JOIN {SCHEMA}.meta_schema s ON s.id = t.schema_id
WHERE s.datasource_id = $1 AND t.status <> 'deprecated'
ORDER BY s.name, t.name, c.ordinal, c.name
"""


async def list_datasource_columns(datasource_id: int) -> list[dict]:
    """扁平列清单：指标表单选默认时间字段 / 维度时用。"""
    rows = await fetch(_DATASOURCE_COLUMNS_SQL, datasource_id)
    return [dict(r) for r in rows]


def _build_update(fields: dict, allowed: dict[str, str], json_fields: set[str]) -> tuple[str, list]:
    """白名单拼 SET 子句；json_fields 的值用 ::jsonb 绑定。"""
    sets: list[str] = []
    params: list[Any] = []
    for key, column in allowed.items():
        if key not in fields:
            continue
        value = fields[key]
        params.append(value)
        if key in json_fields:
            sets.append(f"{column} = ${len(params)}::jsonb")
        elif key == "synonyms":
            sets.append(f"{column} = ${len(params)}::text[]")
        else:
            sets.append(f"{column} = ${len(params)}")
    if not sets:
        raise ValueError("没有可更新的字段")
    return ", ".join(sets), params


async def update_table(table_id: int, fields: dict) -> None:
    sets, params = _build_update(fields, _TABLE_FIELDS, set())
    params.append(table_id)
    row = await fetchrow(
        f"UPDATE {SCHEMA}.meta_table SET {sets}, updated_at = now() WHERE id = ${len(params)} RETURNING id",
        *params,
    )
    if not row:
        raise LookupError("表不存在")


async def update_column(column_id: int, fields: dict) -> dict:
    sets, params = _build_update(fields, _COLUMN_FIELDS, {"value_domain"})
    params.append(column_id)
    row = await fetchrow(
        f"UPDATE {SCHEMA}.meta_column SET {sets}, updated_at = now() "
        f"WHERE id = ${len(params)} RETURNING id, name, role, default_agg, "
        f"synonyms, value_domain, business_desc",
        *params,
    )
    if not row:
        raise LookupError("列不存在")
    item = dict(row)
    item["value_domain"] = _json_value(item.get("value_domain"))
    return item


# ═══════════════════════════════════════════════════════════
# 指标卡
# ═══════════════════════════════════════════════════════════

_METRICS_SQL = f"""
SELECT id, name, synonyms, definition, expression, default_filters,
       default_time_field, grain, dimensions, owner, version, status, schema_name
FROM {SCHEMA}.meta_metric
WHERE datasource_id = $1
  AND ($2::text = '' OR schema_name = $2)
ORDER BY (status = 'verified') DESC, id
"""


async def list_metrics(datasource_id: int, schema: str = "") -> list[dict]:
    rows = await fetch(_METRICS_SQL, datasource_id, schema.strip())
    return [dict(r) for r in rows]


async def create_metric(datasource_id: int, fields: dict) -> dict:
    """新建指标卡；同名先报错，避免 upsert 静默覆盖已有口径。"""
    name = fields.get("name") or ""
    exists = await fetchrow(
        f"SELECT id FROM {SCHEMA}.meta_metric WHERE datasource_id = $1 AND name = $2",
        datasource_id,
        name,
    )
    if exists:
        raise LookupError(f"指标 '{name}' 已存在")
    metric_id = await pg_store.upsert_metric(
        datasource_id,
        name=name,
        synonyms=fields.get("synonyms") or [],
        definition=fields.get("definition") or "",
        expression=fields.get("expression") or "",
        default_filters=fields.get("default_filters") or "",
        grain=fields.get("grain") or "",
        dimensions=fields.get("dimensions") or [],
        status=fields.get("status") or "draft",
        default_time_field=fields.get("default_time_field") or "",
        schema_name=fields.get("schema_name") or "",
    )
    return await get_metric(metric_id)


async def get_metric(metric_id: int) -> dict:
    row = await fetchrow(
        f"SELECT id, name, synonyms, definition, expression, default_filters, "
        f"default_time_field, grain, dimensions, owner, version, status, schema_name "
        f"FROM {SCHEMA}.meta_metric WHERE id = $1",
        metric_id,
    )
    if not row:
        raise LookupError("指标不存在")
    return dict(row)


async def update_metric(metric_id: int, fields: dict) -> dict:
    current = await fetchrow(
        f"SELECT datasource_id, name FROM {SCHEMA}.meta_metric WHERE id = $1",
        metric_id,
    )
    if not current:
        raise LookupError("指标不存在")
    new_name = fields.get("name")
    if new_name and new_name != current["name"]:
        conflict = await fetchrow(
            f"SELECT id FROM {SCHEMA}.meta_metric WHERE datasource_id = $1 AND name = $2 AND id <> $3",
            current["datasource_id"],
            new_name,
            metric_id,
        )
        if conflict:
            raise LookupError(f"指标 '{new_name}' 已存在")
    sets, params = _build_update(fields, _METRIC_FIELDS, set())
    params.append(metric_id)
    row = await fetchrow(
        f"UPDATE {SCHEMA}.meta_metric SET {sets}, version = version + 1, "
        f"updated_at = now() WHERE id = ${len(params)} RETURNING id",
        *params,
    )
    if not row:
        raise LookupError("指标不存在")
    return await get_metric(metric_id)


# ═══════════════════════════════════════════════════════════
# 关系边
# ═══════════════════════════════════════════════════════════

_RELATIONS_SQL = f"""
SELECT r.id, r.rel_type, r.confidence, r.verified, r.from_columns, r.to_columns,
       fs.name AS from_schema, ft.name AS from_table,
       ts.name AS to_schema, tt.name AS to_table
FROM {SCHEMA}.meta_relation r
JOIN {SCHEMA}.meta_table ft ON ft.id = r.from_table_id
JOIN {SCHEMA}.meta_schema fs ON fs.id = ft.schema_id
JOIN {SCHEMA}.meta_table tt ON tt.id = r.to_table_id
JOIN {SCHEMA}.meta_schema ts ON ts.id = tt.schema_id
WHERE r.datasource_id = $1
  AND ($2::text = '' OR fs.name = $2 OR ts.name = $2)
ORDER BY r.verified, r.id
"""


async def list_relations(datasource_id: int, schema: str = "") -> list[dict]:
    """关系边按 schema 过滤：起点或终点落在该 schema 即命中。"""
    rows = await fetch(_RELATIONS_SQL, datasource_id, schema.strip())
    return [dict(r) for r in rows]


async def set_relation_verified(relation_id: int, verified: bool) -> None:
    row = await fetchrow(
        f"UPDATE {SCHEMA}.meta_relation SET verified = $2, updated_at = now() WHERE id = $1 RETURNING id",
        relation_id,
        bool(verified),
    )
    if not row:
        raise LookupError("关系边不存在")
