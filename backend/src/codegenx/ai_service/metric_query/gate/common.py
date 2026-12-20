"""门禁共享工具与常量：规范化、引用序列化、通用工具函数。

只放无业务语义的纯函数；任何具体门禁规则都在 gate/compile 或 gate/execute 下。
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

from codegenx.ai_service.metric_query.constants import ErrorCode, QAError
from codegenx.ai_service.metric_query.gate.context import GateReport
from codegenx.ai_service.metric_query.lookup import SemanticLookup

TableKey = tuple[str, str]  # (schema, table)

UNSUPPORTED_EXPR = re.compile(r"\b(over|union|intersect|except|with|select)\b", re.IGNORECASE)
WRITE_EXPR = re.compile(r"\b(insert|update|delete|drop|alter|create|truncate)\b", re.IGNORECASE)
UNSAFE_FRAGMENT = re.compile(r";|--|/\*|\*/")
METRIC_AGGREGATORS = frozenset({"SUM", "COUNT", "COUNT_DISTINCT", "AVG", "MAX", "MIN"})


def norm(value: Any) -> str:
    return str(value or "").strip().lower()


def quote_identifier(name: Any) -> str:
    """双引号包裹标识符（与 compiler._quote 一致），防御性处理内部双引号。"""
    text = str(name or "")
    if not text or UNSAFE_FRAGMENT.search(text):
        raise ValueError(f"非法标识符: {name!r}")
    return '"' + text.replace('"', '""') + '"'


def fail_gate(
    report: GateReport,
    gate: str,
    code: ErrorCode,
    message: str,
    candidates: list[Any] | None = None,
    hint: str = "",
) -> None:
    report.add(gate, False, code.value, message)
    error = QAError(code, message, candidates=candidates, hint=hint)
    error.gate_report = report
    raise error


def same_value(left: Any, right: Any) -> bool:
    if left == right:
        return True
    return norm(left) == norm(right)


def domain_items(domain: Any) -> list[Any]:
    """把 value_domain 归一为候选值列表（支持列表 / 映射两种形态）。"""
    if domain is None:
        return []
    if isinstance(domain, dict):
        values = domain.get("values")
        if isinstance(values, list):
            return list(values)
        return [k for k in domain if k != "values"]
    if isinstance(domain, list):
        result = []
        for item in domain:
            if isinstance(item, dict):
                if "value" in item:
                    result.append(item["value"])
                elif "code" in item:
                    result.append(item["code"])
            else:
                result.append(item)
        return result
    return []


def canonical_value(value: Any, domain: Any) -> tuple[Any, bool]:
    """把过滤值映射到值域内的标准值；无值域时不校验。"""
    items = domain_items(domain)
    if not items:
        return value, True
    for candidate in items:
        if same_value(value, candidate):
            return candidate, True
    # 映射形态：{标准值: [同义词...]}
    if isinstance(domain, dict):
        for canonical, aliases in domain.items():
            if canonical == "values" or not isinstance(aliases, (list, tuple)):
                continue
            if any(same_value(value, alias) for alias in aliases):
                return canonical, True
    return value, False


def as_date(value: Any) -> date | None:
    """把 freshness 值（date/datetime/ISO 字符串）归一为 date；无法解析返回 None。"""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
        except ValueError:
            try:
                return date.fromisoformat(text[:10])
            except ValueError:
                return None
    return None


def table_key(schema: str, table: str) -> str:
    return f"{schema}.{table}" if schema else table


async def is_physical_object(lookup: SemanticLookup, name: str) -> bool:
    """识别 intent 中夹带的物理对象名（schema.table 或已知表名）。"""
    text = str(name or "").strip()
    if "." in text:
        return True
    key = norm(text)
    return any(norm(table) == key for table in await lookup.table_names())
