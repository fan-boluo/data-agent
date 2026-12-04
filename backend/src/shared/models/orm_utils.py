"""SQLAlchemy ORM 公共工具：列类型辅助 + 结果转 dict。

跨业务域可复用；各域专属函数（如 trace 侧 asyncpg_row_to_dict）留在域内。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, overload

import sqlalchemy as sa

# ------------------------------------------------------------ SQLAlchemy 列类型辅助


def tstz_column() -> sa.TIMESTAMP:
    """TIMESTAMPTZ 列类型（PG 方言无 TIMESTAMPTZ 类名，timezone=True 等价）。"""
    return sa.TIMESTAMP(timezone=True)


def now_default() -> sa.TextClause:
    """TIMESTAMPTZ 列默认值：now()。"""
    return sa.text("now()")


def jsonb_default(value: str = "{}") -> sa.TextClause:
    """JSONB 列默认值：'{}' / '[]'（配合 SQLAlchemy server_default 用）。"""
    return sa.text(f"'{value}'::jsonb")


# ------------------------------------------------------------ ORM / Row 转换


@overload
def orm_to_dict(obj: None) -> None: ...


@overload
def orm_to_dict(obj: object) -> dict[str, Any]: ...


def orm_to_dict(obj: Any) -> dict[str, Any] | None:
    """ORM 实体 → dict（列名 → 值；JSONB 列已是 Python 对象，无需 loads）。"""
    if obj is None:
        return None
    # ColumnCollection 迭代产出 Column 对象，取列名必须走 keys()
    return {name: getattr(obj, name) for name in obj.__table__.columns.keys()}  # noqa: SIM118


def avg(values: list[float]) -> float | None:
    """均值（无样本返回 None，避免前端把"没数据"显示成 0）。"""
    return round(sum(values) / len(values), 4) if values else None


def utcnow() -> datetime:
    """UTC 当前时间（带 tzinfo，直接给 TIMESTAMPTZ 列用）。"""
    return datetime.now(UTC)
