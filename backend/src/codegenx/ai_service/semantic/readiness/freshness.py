"""数据新鲜度探针（G4 数据就绪）：按约定批次列名探测业务表的最新写入时间。

新鲜度口径：新鲜度 = 数据批次时间（update_time/etl_date 这类"本行何时写入"的列），
不是业务发生时间——维度表（城市/地址类）没有业务时间列，但批次列每张表都有。
约定列名按 _FRESHNESS_COLUMN_NAMES 优先级解析；表未登记任何约定列则跳过探测
（少探不猜，降级不阻断编译）。

探测 I/O：用只读业务账号查 SELECT MAX(批次列)。探测失败一律降级为空值（不阻断），
只有明确查到日期才会由 gate.time_gate.check_data_readiness 触发 E_DATA_NOT_READY。
"""

from __future__ import annotations

import asyncio
import re
from typing import Any

from shared import log

# 约定批次列名（新鲜度探测依据）：按优先级排列，命中即用；大小写不敏感匹配。
# 规定：进入语义层的表应携带其中一列（软规定，readiness 画像提示缺口）。
FRESHNESS_COLUMN_NAMES: tuple[str, ...] = (
    "update_time",
    "etl_date"
)

_FRESHNESS_LOWER = {name.lower() for name in FRESHNESS_COLUMN_NAMES}

# 标识符白名单：时间字段名来自语义层，仍做一次形态校验杜绝注入
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")


def is_freshness_column(name: str) -> bool:
    """列名是否命中约定批次列（大小写不敏感）。"""
    return str(name or "").strip().lower() in _FRESHNESS_LOWER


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
    """探测单表批次列的 MAX 值；未登记数据集/无数据/异常均返回 None（降级不阻断）。"""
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
        log.warning("semantic freshness probe skipped: {}", exc)
        return None
    except Exception as exc:  # noqa: BLE001 - 新鲜度探测失败不影响主查询链路
        log.warning("semantic freshness probe failed (ignored): {}", exc)
        return None
    if not row:
        return None
    return row.get("latest")


async def probe_freshness(
    db_name: str,
    targets: dict[tuple[str, str], str],
) -> dict[str, Any]:
    """批量探测；targets 为 {(schema, table): 批次列}，返回 {"schema.table": latest}。

    并发探测，单项失败不影响其他表；仅收录非空的 MAX 值。
    """
    if not targets:
        return {}

    async def one(schema: str, table: str, column: str) -> tuple[str, Any] | None:
        value = await probe_table_freshness(db_name, schema, table, column)
        key = f"{schema}.{table}" if schema else table
        return (key, value) if value is not None else None

    results = await asyncio.gather(
        *(one(schema, table, column) for (schema, table), column in targets.items()),
        return_exceptions=True,
    )
    out: dict[str, Any] = {}
    for item in results:
        if isinstance(item, BaseException) or item is None:
            continue
        key, value = item
        out[key] = value
    return out
