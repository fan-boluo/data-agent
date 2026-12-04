"""语义层元数据读取 + 契约/快照落库（PostgreSQL semantic schema）。

只做数据访问：
  - 元数据按 datasource_id 过滤，排除 deprecated，verified 优先；
  - 名称与同义词的精确匹配由 gates 基于本模块返回的卡片完成；
  - query_contract 保存编译产物与门禁报告，query_snapshot 保存执行结果指纹。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from db.postgres.postgres_client import execute, fetch, fetchrow

SCHEMA = "semantic"


# ═══════════════════════════════════════════════════════════
# 元数据卡片
# ═══════════════════════════════════════════════════════════


@dataclass(frozen=True)
class MetricCard:
    id: int
    name: str
    expression: str
    default_filters: str = ""
    default_time_field: str = ""
    dimensions: tuple[str, ...] = ()
    synonyms: tuple[str, ...] = ()
    status: str = "draft"
    definition: str = ""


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

    # ── 名称匹配（精确，不做相似度替换） ──────────────────────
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


# ═══════════════════════════════════════════════════════════
# 元数据读取
# ═══════════════════════════════════════════════════════════

_METRIC_SQL = f"""
SELECT id, name, synonyms, definition, expression, default_filters,
       dimensions, default_time_field, status
FROM {SCHEMA}.meta_metric
WHERE datasource_id = $1 AND status <> 'deprecated'
ORDER BY (status = 'verified') DESC, id
"""

_COLUMN_SQL = f"""
SELECT c.id, c.table_id, c.name, c.ordinal, c.data_type, c.synonyms,
       c.role, c.default_agg, c.value_domain,
       t.name AS table_name, t.primary_key, t.status AS table_status,
       s.name AS schema_name
FROM {SCHEMA}.meta_column c
JOIN {SCHEMA}.meta_table t ON t.id = c.table_id
JOIN {SCHEMA}.meta_schema s ON s.id = t.schema_id
WHERE s.datasource_id = $1 AND t.status <> 'deprecated'
ORDER BY (t.status = 'verified') DESC, c.table_id, c.ordinal, c.name
"""

_RELATION_SQL = f"""
SELECT r.id, r.from_columns, r.to_columns, r.rel_type, r.confidence, r.verified,
       ft.name AS from_table, fs.name AS from_schema,
       tt.name AS to_table, ts.name AS to_schema
FROM {SCHEMA}.meta_relation r
JOIN {SCHEMA}.meta_table ft ON ft.id = r.from_table_id
JOIN {SCHEMA}.meta_schema fs ON fs.id = ft.schema_id
JOIN {SCHEMA}.meta_table tt ON tt.id = r.to_table_id
JOIN {SCHEMA}.meta_schema ts ON ts.id = tt.schema_id
WHERE r.datasource_id = $1
  AND r.verified
  AND ft.status <> 'deprecated' AND tt.status <> 'deprecated'
ORDER BY r.confidence DESC, r.id
"""


def _json_value(value: Any) -> Any:
    """asyncpg 未注册 jsonb 编解码器时返回字符串，这里统一还原。"""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


async def list_datasources() -> list[dict]:
    rows = await fetch(f"SELECT id, name FROM {SCHEMA}.meta_datasource WHERE enabled ORDER BY id")
    return [dict(r) for r in rows]


async def resolve_datasource(name: str | None) -> tuple[int, str]:
    """按名称解析数据源；未找到抛 LookupError（工具层转可读提示）。"""
    target = str(name or "").strip()
    if not target:
        raise LookupError("未指定数据源")
    row = await fetchrow(
        f"SELECT id, name FROM {SCHEMA}.meta_datasource WHERE name = $1 AND enabled",
        target,
    )
    if not row:
        known = ", ".join(d["name"] for d in await list_datasources()) or "无"
        raise LookupError(f"未知数据源 '{target}'（已注册：{known}）")
    return int(row["id"]), str(row["name"])


async def load_meta(datasource_id: int, datasource: str = "") -> SemanticMeta:
    """读取指标 / 列 / 已确认关系边（一次查询三张表）。"""
    metric_rows = await fetch(_METRIC_SQL, datasource_id)
    column_rows = await fetch(_COLUMN_SQL, datasource_id)
    relation_rows = await fetch(_RELATION_SQL, datasource_id)

    metrics = [
        MetricCard(
            id=int(r["id"]),
            name=str(r["name"]),
            expression=str(r["expression"] or ""),
            default_filters=str(r["default_filters"] or ""),
            default_time_field=str(r["default_time_field"] or ""),
            dimensions=tuple(r["dimensions"] or ()),
            synonyms=tuple(r["synonyms"] or ()),
            status=str(r["status"] or "draft"),
            definition=str(r["definition"] or ""),
        )
        for r in metric_rows
    ]
    columns = [
        ColumnCard(
            id=int(r["id"]),
            table_id=int(r["table_id"]),
            schema=str(r["schema_name"] or ""),
            table=str(r["table_name"]),
            name=str(r["name"]),
            data_type=str(r["data_type"] or ""),
            ordinal=int(r["ordinal"] or 0),
            role=str(r["role"] or "unknown"),
            default_agg=str(r["default_agg"] or ""),
            value_domain=_json_value(r["value_domain"]),
            synonyms=tuple(r["synonyms"] or ()),
            primary_key=tuple(r["primary_key"] or ()),
            table_status=str(r["table_status"] or "draft"),
        )
        for r in column_rows
    ]
    relations = [
        RelationEdge(
            id=int(r["id"]),
            from_schema=str(r["from_schema"] or ""),
            from_table=str(r["from_table"]),
            to_schema=str(r["to_schema"] or ""),
            to_table=str(r["to_table"]),
            from_columns=tuple(r["from_columns"] or ()),
            to_columns=tuple(r["to_columns"] or ()),
            rel_type=str(r["rel_type"] or "declared"),
            confidence=float(r["confidence"] or 0.0),
            verified=bool(r["verified"]),
        )
        for r in relation_rows
    ]
    return SemanticMeta(
        datasource=datasource,
        datasource_id=datasource_id,
        metrics=metrics,
        columns=columns,
        relations=relations,
    )


# ═══════════════════════════════════════════════════════════
# 契约落库
# ═══════════════════════════════════════════════════════════


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


async def save_contract(
    *,
    datasource_id: int,
    datasource: str,
    intent: dict,
    contract: dict,
    sql: str,
    params: list,
    status: str = "compiled",
    error_code: str = "",
    gate_report: list | None = None,
    user_id: str = "",
    app_id: str = "",
    session_id: str = "",
    turn_id: str = "",
    result_fingerprint: str = "",
) -> int:
    """写入一次契约（成功为 compiled，失败留 rejected 供回放）。"""
    row = await fetchrow(
        f"""
        INSERT INTO {SCHEMA}.query_contract
          (user_id, app_id, session_id, turn_id, datasource_id, datasource,
           intent_json, contract_json, resolved_sql, params, result_fingerprint,
           status, error_code, gate_report)
        VALUES ($1, $2, $3, $4, $5, $6,
                $7::jsonb, $8::jsonb, $9, $10::jsonb, $11,
                $12, $13, $14::jsonb)
        RETURNING id
        """,
        user_id,
        app_id,
        session_id,
        turn_id,
        datasource_id,
        datasource,
        _dumps(intent),
        _dumps(contract),
        sql,
        _dumps(params),
        result_fingerprint,
        status,
        error_code,
        _dumps(gate_report or []),
    )
    return int(row["id"])


async def load_contract(contract_id: int) -> dict | None:
    """按契约 id 读回执行所需字段。"""
    row = await fetchrow(
        f"""
        SELECT id, datasource_id, datasource, intent_json, contract_json,
               resolved_sql, params, status, error_code, gate_report,
               result_fingerprint, session_id, turn_id, created_at
        FROM {SCHEMA}.query_contract
        WHERE id = $1
        """,
        contract_id,
    )
    if not row:
        return None
    item = dict(row)
    item["contract_json"] = _json_value(item.get("contract_json")) or {}
    item["intent_json"] = _json_value(item.get("intent_json")) or {}
    item["params"] = _json_value(item.get("params")) or []
    item["gate_report"] = _json_value(item.get("gate_report")) or []
    return item


async def load_recent_contract(
    session_id: str,
    datasource: str = "",
    k: int = 3,
) -> list[dict]:
    """追问复用的基座：同会话最近 K 条 compiled 契约（§7.2）。"""
    rows = await fetch(
        f"""
        SELECT id, intent_json, contract_json, datasource, created_at
        FROM {SCHEMA}.query_contract
        WHERE session_id = $1 AND status = 'compiled'
          AND ($2::text = '' OR datasource = $2)
        ORDER BY created_at DESC
        LIMIT $3::int
        """,
        session_id,
        datasource or "",
        max(1, int(k)),
    )
    result = []
    for r in rows:
        item = dict(r)
        item["intent_json"] = _json_value(item.get("intent_json")) or {}
        item["contract_json"] = _json_value(item.get("contract_json")) or {}
        result.append(item)
    return result


async def save_snapshot(
    *,
    contract_id: int,
    turn_id: str = "",
    row_count: int = 0,
    data_version: str = "",
    result_fingerprint: str = "",
    result_ref: str = "",
) -> int:
    row = await fetchrow(
        f"""
        INSERT INTO {SCHEMA}.query_snapshot
          (turn_id, contract_id, row_count, data_version, result_fingerprint, result_ref)
        VALUES ($1, $2, $3, $4, $5, $6)
        RETURNING id
        """,
        turn_id,
        contract_id,
        int(row_count),
        data_version,
        result_fingerprint,
        result_ref,
    )
    return int(row["id"])


async def touch_contract_result(contract_id: int, result_fingerprint: str) -> None:
    """执行后把结果指纹回写契约，供一致性回归比对。"""
    await execute(
        f"UPDATE {SCHEMA}.query_contract SET result_fingerprint = $2 WHERE id = $1",
        contract_id,
        result_fingerprint,
    )
