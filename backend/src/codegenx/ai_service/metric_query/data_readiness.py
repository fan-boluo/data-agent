"""G4 数据就绪探针：从业务库探测指标时间字段的最新可用日期，注入门禁上下文。

编译链路（gates.run_gates）保持同步纯函数；本模块负责唯一的 I/O 部分——
用只读业务账号查 SELECT MAX(time_column)。探测失败一律降级为空字典（不阻断编译），
由上层决定是否把"未探测到新鲜度"记为提示；只有明确查到日期才会触发 E_DATA_NOT_READY。
"""

from __future__ import annotations

import re
from typing import Any

from shared import log

# 标识符白名单：时间字段名来自语义层，仍做一次形态校验杜绝注入
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")


def _quote_ident(value: Any) -> str:
    text = str(value or "").strip()
    if not text or not _IDENT_RE.match(text):
        raise ValueError(f"非法标识符: {text!r}")
    return f'"{text}"'


async def probe_table_freshness(
    db_name: str,
    schema: str,
    table: str,
    time_column: str,
) -> Any | None:
    """探测单表时间字段的 MAX 值；未登记数据集/无数据/异常均返回 None（降级不阻断）。"""
    if not all([db_name, table, time_column]):
        return None
    col = _quote_ident(time_column)
    tbl = _quote_ident(table)
    relation = f"{_quote_ident(schema)}.{tbl}" if schema else tbl
    sql = f"SELECT MAX({col}) AS latest FROM {relation}"
    try:
        from db.postgres import business_client  # 函数内 import 避免模块级循环依赖

        row = await business_client.fetchrow(db_name, sql, timeout_seconds=5)
    except ValueError as exc:
        # 未登记数据集 / 标识符非法：明确告警但不阻断
        log.warning("metric-query freshness probe skipped: {}", exc)
        return None
    except Exception as exc:  # noqa: BLE001 - 新鲜度探测失败不影响主查询链路
        log.warning("metric-query freshness probe failed (ignored): {}", exc)
        return None
    if not row:
        return None
    return row.get("latest")


async def probe_for_tables(
    db_name: str,
    targets: list[tuple[str, str, str]],
) -> dict[str, Any]:
    """批量探测；targets 为 [(schema, table, time_column)]，返回 {"schema.table": latest}。

    去重且并发探测，单项失败不影响其他表；仅收录非空的 MAX 值。
    """
    if not targets:
        return {}
    import asyncio

    seen: set[tuple[str, str, str]] = []
    for item in targets:
        if item not in seen:
            seen.append(item)

    async def one(target: tuple[str, str, str]) -> tuple[str, Any] | None:
        schema, table, column = target
        value = await probe_table_freshness(db_name, schema, table, column)
        key = f"{schema}.{table}" if schema else table
        return (key, value) if value is not None else None

    results = await asyncio.gather(*(one(t) for t in seen), return_exceptions=True)
    out: dict[str, Any] = {}
    for item in results:
        if isinstance(item, BaseException) or item is None:
            continue
        key, value = item
        out[key] = value
    return out
