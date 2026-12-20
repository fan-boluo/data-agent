"""契约执行器：只读安全复核 → 单语句校验 → 业务库执行 → 结果指纹。

只负责"执行已编译契约 SQL"，不接受任意 SQL；跨数据集校验在 query_service 编排层。
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from codegenx.ai_service.utils.dbutils import check_sql_safety

# 多语句/注释特征：执行前二次拦截，防止编译后被篡改
_MULTI_STMT_TOKENS = (";", "--", "/*", "*/")

# 契约 JSONB 往返后需还原为 Python 原生类型的 cast（asyncpg 拒绝字符串作为
# timestamp/date/int 参数，即便 SQL 已带 ::cast）；编译期 params 含 datetime/数值，
# 落库 JSONB 后变字符串，执行前按下表还原。
_CAST_PARSERS: dict[str, Any] = {
    "timestamp": datetime.fromisoformat,
    "timestamptz": datetime.fromisoformat,
    "date": date.fromisoformat,
    "smallint": int,
    "integer": int,
    "bigint": int,
    "int2": int,
    "int4": int,
    "int8": int,
    "numeric": Decimal,
    "decimal": Decimal,
    "real": float,
    "double precision": float,
    "float4": float,
    "float8": float,
}
_CAST_PATTERN = re.compile(r"\$(\d+)::([a-z][a-z0-9_]*)")


def _hydrate_params(sql: str, params: list[Any]) -> list[Any]:
    """按 SQL 显式 cast 还原 JSONB 往返后的时间类参数；还原失败保留原值（让 DB 报错）。"""
    casts: dict[int, str] = {}
    for match in _CAST_PATTERN.finditer(sql):
        casts[int(match.group(1))] = match.group(2)
    hydrated: list[Any] = []
    for idx, value in enumerate(params, 1):
        parser = _CAST_PARSERS.get(casts.get(idx, ""))
        if parser is not None and isinstance(value, str):
            try:
                hydrated.append(parser(value))
                continue
            except (ValueError, InvalidOperation):
                pass
        hydrated.append(value)
    return hydrated


async def run_contract_sql(sql: str, params: list[Any], db_name: str, schema: str) -> list[dict[str, Any]]:
    """执行契约 SQL；安全校验失败抛 ValueError（由调用方转结构化错误）。"""
    check_sql_safety(sql)  # 只读关键字白名单 + 注释拦截
    body = sql.rstrip().rstrip(";")
    if any(token in body for token in _MULTI_STMT_TOKENS):
        raise ValueError("契约 SQL 含多语句或注释，拒绝执行")

    from db.postgres import business_client  # 函数内 import 避免模块级循环依赖

    return await business_client.query(db_name, sql, schema=schema, params=_hydrate_params(sql, params))


def result_fingerprint(rows: list[dict[str, Any]]) -> str:
    """结果指纹：列集合 + 行内容，用于一致性回归比对。"""
    columns = sorted(rows[0].keys()) if rows else []
    payload = {"columns": columns, "rows": rows}
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()
