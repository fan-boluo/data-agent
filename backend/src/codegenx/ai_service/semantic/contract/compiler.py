"""确定性 SQL 编译器：ResolvedQuery → SQL（docs/问答设计.md §2.2）。

约束：
  - 标识符全部来自语义层元数据并加双引号，绝不拼接用户输入；
  - 指标表达式取自指标卡，别名 m0/m1…；维度别名 d0/d1…；
  - JOIN 只消费 gates 产出的 verified 路径，缺路径直接失败（禁止隐式笛卡尔积）；
  - 过滤与时间值一律参数化（$1..$n），LIMIT 强制且从 config.qa 读取上下限。
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from typing import Any

from codegenx.ai_service.semantic.contract.errors import ErrorCode, QAError
from codegenx.ai_service.semantic.contract.gates import (
    GRAINS,
    ColumnRef,
    JoinStep,
    ResolvedFilter,
    ResolvedQuery,
)
from codegenx.ai_service.semantic.contract.intent import QueryIntent
from codegenx.ai_service.semantic.contract.time_parser import previous_period
from codegenx.ai_service.utils.config import config

_UNSAFE_FRAGMENT = re.compile(r";|--|/\*|\*/")

_OP_SQL = {
    "eq": "=",
    "ne": "<>",
    "gt": ">",
    "gte": ">=",
    "lt": "<",
    "lte": "<=",
    "like": "LIKE",
    "not_like": "NOT LIKE",
}


def _quote(name: str) -> str:
    """双引号包裹标识符；内部双引号按 SQL 规则转义。"""
    text = str(name or "")
    if not text:
        raise QAError(ErrorCode.E_COMPILE_FAILED, "语义层存在空标识符")
    return '"' + text.replace('"', '""') + '"'


def _table_ref(schema: str, table: str) -> str:
    return f"{_quote(schema)}.{_quote(table)}" if schema else _quote(table)


def _column_ref(ref: ColumnRef) -> str:
    return f"{_table_ref(ref.schema, ref.table)}.{_quote(ref.column)}"


def _sql_cast(data_type: str) -> str:
    """按列类型给参数加显式 cast，保证 asyncpg 绑定类型确定。"""
    dtype = str(data_type or "").lower()
    if "timestamp" in dtype:
        return "::timestamp" if "without time zone" in dtype else "::timestamptz"
    if re.search(r"\bdate\b", dtype):
        return "::date"
    for token in ("bigint", "smallint", "integer", "int8", "int4", "int2"):
        if re.search(rf"\b{token}\b", dtype):
            return f"::{token}"
    if re.search(r"\b(numeric|decimal|double precision|real|float4|float8)\b", dtype):
        return "::numeric"
    if re.search(r"\b(bool|boolean)\b", dtype):
        return "::boolean"
    if re.search(r"\b(text|varchar|character varying|char|uuid|jsonb|json)\b", dtype):
        return "::text"
    return ""


def _time_literal(value: datetime, data_type: str) -> tuple[str, str]:
    """时间参数格式与 cast：日期列传 date，timestamp 列传本地时间文本。"""
    dtype = str(data_type or "").lower()
    if "timestamp" in dtype:
        if "without time zone" in dtype:
            return value.replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S"), "::timestamp"
        return value.isoformat(), "::timestamptz"
    if re.search(r"\bdate\b", dtype):
        return value.date().isoformat(), "::date"
    return value.isoformat(), "::timestamptz"


def compile_query(
    resolved: ResolvedQuery,
    intent: QueryIntent,
) -> tuple[str, list[Any], dict[str, Any]]:
    """返回 (sql, params, contract_dict)；contract_dict 含 intent/resolved/join_plan/fingerprint。"""
    params: list[Any] = []

    def add_param(value: Any, cast: str = "") -> str:
        params.append(value)
        return f"${len(params)}{cast}"

    select_parts: list[str] = []
    group_parts: list[str] = []
    alias_map: dict[str, str] = {}

    # ── 指标：表达式来自指标卡，别名为 m0/m1… ───────────────
    for idx, metric in enumerate(resolved.metrics):
        expression = str(metric.expression or "").strip()
        if not expression:
            raise QAError(ErrorCode.E_COMPILE_FAILED, f"指标表达式为空: {metric.name}")
        if _UNSAFE_FRAGMENT.search(expression):
            raise QAError(ErrorCode.E_UNSAFE_SQL, f"指标表达式含非法片段: {metric.name}")
        alias = f"m{idx}"
        select_parts.append(f"{expression} AS {_quote(alias)}")
        alias_map.setdefault(metric.name, _quote(alias))

    # ── 维度：物理列来自元数据，别名为 d0/d1… ───────────────
    for idx, dimension in enumerate(resolved.dimensions):
        expression = _column_ref(dimension)
        alias = f"d{idx}"
        select_parts.append(f"{expression} AS {_quote(alias)}")
        alias_map.setdefault(dimension.logical or dimension.column, _quote(alias))
        group_parts.append(expression)

    # ── 明细选列：物理列来自元数据，别名为 f0/f1… ───────────
    if resolved.detail:
        for idx, ref in enumerate(resolved.fields):
            expression = _column_ref(ref)
            alias = f"f{idx}"
            select_parts.append(f"{expression} AS {_quote(alias)}")
            alias_map.setdefault(ref.logical or ref.column, _quote(alias))

    # ── 时间粒度：date_trunc 生成受控时间维（明细不分组） ────
    if not resolved.detail and resolved.grain and resolved.grain in GRAINS and resolved.grain_column is not None:
        expression = f"date_trunc('{resolved.grain}', {_column_ref(resolved.grain_column)})"
        alias = f"d{len(resolved.dimensions)}"
        select_parts.append(f"{expression} AS {_quote(alias)}")
        group_parts.append(expression)
        alias_map.setdefault(resolved.grain_column.logical or "time", _quote(alias))

    if not select_parts:
        raise QAError(ErrorCode.E_COMPILE_FAILED, "没有可输出的列")

    select_sql = ", ".join(select_parts)
    from_sql = _table_ref(resolved.base_schema, resolved.base_table)
    join_sql = [_join_clause(step) for step in resolved.join_plan]

    def build_branch(period: str | None, bounds: tuple[datetime, datetime] | None) -> str:
        """单个 SELECT 分支；compare 时用 period 常量和不同时间参数。"""
        conditions: list[str] = []
        if bounds is not None and resolved.time is not None:
            column = resolved.time.column
            start_value, start_cast = _time_literal(bounds[0], column.data_type)
            end_value, end_cast = _time_literal(bounds[1], column.data_type)
            left = add_param(start_value, start_cast)
            right = add_param(end_value, end_cast)
            conditions.append(f"{_column_ref(column)} >= {left}")
            conditions.append(f"{_column_ref(column)} < {right}")

        for item in resolved.filters:
            conditions.extend(_filter_conditions(item, add_param))

        seen_defaults: set[str] = set()
        for metric in resolved.metrics:
            text = str(metric.default_filters or "").strip()
            if not text or text in seen_defaults:
                continue
            if _UNSAFE_FRAGMENT.search(text):
                raise QAError(ErrorCode.E_UNSAFE_SQL, f"指标默认过滤含非法片段: {metric.name}")
            seen_defaults.add(text)
            conditions.append(f"({text})")

        period_sql = f"'{period}' AS {_quote('period')}, " if period else ""
        lines = [
            "SELECT " + period_sql + select_sql,
            "FROM " + from_sql,
            *join_sql,
        ]
        if conditions:
            lines.append("WHERE " + " AND ".join(conditions))
        if resolved.metrics and group_parts:
            lines.append("GROUP BY " + ", ".join(group_parts))
        return "\n".join(lines)

    limit = _normalize_limit(resolved.limit)
    time_bounds = (resolved.time.start, resolved.time.end) if resolved.time else None

    if resolved.compare:
        # 同环比：UNION ALL 两段（本期 / 基期），结果带 period 列
        if resolved.time is None:
            raise QAError(ErrorCode.E_COMPILE_FAILED, "对比查询缺少时间区间")
        prev_start, prev_end = previous_period(
            resolved.time.start, resolved.time.end, resolved.compare
        )
        current_sql = build_branch("current", time_bounds)
        previous_sql = build_branch("previous", (prev_start, prev_end))
        order_parts = _order_clause(resolved, alias_map, allow_primary_key=False)
        order_parts.append(f"{_quote('period')} ASC")
        sql = (
            "SELECT * FROM (\n"
            + current_sql
            + "\nUNION ALL\n"
            + previous_sql
            + f'\n) AS "q"\nORDER BY ' + ", ".join(order_parts)
            + f"\nLIMIT {limit}"
        )
    else:
        order_parts = _order_clause(resolved, alias_map, allow_primary_key=True)
        sql_parts = [build_branch(None, time_bounds)]
        if order_parts:
            sql_parts.append("ORDER BY " + ", ".join(order_parts))
        sql_parts.append(f"LIMIT {limit}")
        sql = "\n".join(sql_parts)

    payload = {
        "intent": intent.model_dump(),
        "resolved": resolved.to_dict(),
        "join_plan": [step.__dict__.copy() for step in resolved.join_plan],
        "sql": sql,
        "params": params,
    }
    fingerprint = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()
    contract = {
        **payload,
        "schema": resolved.base_schema,
        "datasource": resolved.datasource,
        "fingerprint": fingerprint,
    }
    return sql, params, contract


def _filter_conditions(item: ResolvedFilter, add_param) -> list[str]:
    """单条过滤 → SQL 条件；值全部参数化并按列类型 cast。"""
    expression = _column_ref(item.column)
    op = item.op
    # LIKE 由 PG 推断 text 参数类型，不做数值 cast
    cast = "" if op in ("like", "not_like") else _sql_cast(item.column.data_type)

    if op == "is_null":
        return [f"{expression} IS NULL"]
    if op == "is_not_null":
        return [f"{expression} IS NOT NULL"]
    if op in ("in", "not_in"):
        if not item.values:
            raise QAError(ErrorCode.E_INTENT_INCOMPLETE, f"{op} 缺少过滤值")
        placeholders = ", ".join(add_param(value, cast) for value in item.values)
        keyword = "IN" if op == "in" else "NOT IN"
        return [f"{expression} {keyword} ({placeholders})"]
    if op == "between":
        if len(item.values) != 2:
            raise QAError(ErrorCode.E_INTENT_INCOMPLETE, "between 需要 2 个过滤值")
        low = add_param(item.values[0], cast)
        high = add_param(item.values[1], cast)
        return [f"{expression} BETWEEN {low} AND {high}"]
    operator = _OP_SQL.get(op)
    if not operator or not item.values:
        raise QAError(ErrorCode.E_UNSAFE_SQL, f"不支持的操作符或缺少过滤值: {op}")
    placeholder = add_param(item.values[0], cast)
    return [f"{expression} {operator} {placeholder}"]


def _join_clause(step: JoinStep) -> str:
    """LEFT JOIN … ON 左列 = 右列（连接列全部来自元数据）。"""
    if not step.left_columns or len(step.left_columns) != len(step.right_columns):
        raise QAError(
            ErrorCode.E_JOIN_UNVERIFIED,
            f"关系边缺少可用的连接列: {step.left_table} -> {step.right_table}",
        )
    left_table = _table_ref(step.left_schema, step.left_table)
    right_table = _table_ref(step.right_schema, step.right_table)
    ons = [
        f"{left_table}.{_quote(left)} = {right_table}.{_quote(right)}"
        for left, right in zip(step.left_columns, step.right_columns)
    ]
    join_type = "LEFT JOIN" if step.join_type == "left" else "INNER JOIN"
    return f"{join_type} {right_table} ON " + " AND ".join(ons)


def _normalize_limit(value: int) -> int:
    """强制 LIMIT：默认/上限取自 config.qa。"""
    default_limit = int(getattr(config.qa, "default_limit", 100) or 100)
    max_limit = int(getattr(config.qa, "max_limit", 1000) or 1000)
    try:
        limit = int(value)
    except (TypeError, ValueError):
        limit = default_limit
    if limit <= 0:
        limit = default_limit
    return min(limit, max_limit)


def _order_clause(
    resolved: ResolvedQuery,
    alias_map: dict[str, str],
    *,
    allow_primary_key: bool = True,
) -> list[str]:
    """用户排序 + 同值 tiebreaker（分组补维度，明细补主键）。"""
    parts: list[str] = []
    used: set[str] = set()

    for order in resolved.orders:
        alias = alias_map.get(order.field)
        if not alias:
            raise QAError(
                ErrorCode.E_COMPILE_FAILED,
                f"排序字段不在输出列: {order.field}",
            )
        parts.append(f"{alias} {order.dir.upper()}")
        used.add(alias)

    tiebreakers: list[str] = []
    dimension_aliases: list[str] = []
    for dimension in resolved.dimensions:
        alias = alias_map.get(dimension.logical or dimension.column)
        if alias:
            dimension_aliases.append(alias)
    if resolved.grain and resolved.grain_column is not None:
        grain_alias = alias_map.get(resolved.grain_column.logical or "time")
        if grain_alias:
            dimension_aliases.append(grain_alias)

    if resolved.metrics or not allow_primary_key:
        # 分组/UNION 查询：ORDER BY 只能引用输出列，用维度别名兜底
        candidates = dimension_aliases
    else:
        # 明细查询：主键兜底；主键缺失时退回维度别名
        candidates = [
            f"{_table_ref(resolved.base_schema, resolved.base_table)}.{_quote(pk)}"
            for pk in resolved.base_primary_key
        ] or dimension_aliases

    for item in candidates:
        if item not in used and item not in tiebreakers:
            tiebreakers.append(item)

    parts.extend(f"{item} ASC" for item in tiebreakers)
    return parts
