"""契约失效判定（纯函数）：内容指纹、指标语义版本、权限版本。

- contract_fingerprint：按编译期同口径重算契约指纹，执行期与存储值比对可发现落库后被篡改
  （与结果行指纹是两个维度，不可互相比较）；
- semantic_bindings_stale：契约携带的指标定义哈希与库中当前定义比对，不一致即
  E_SEMANTIC_STALE，旧契约停止执行并要求重编译（《语义层设计》§6）；
- permission_version_stale：权限版本变更即契约失效。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from codegenx.ai_service.semantic.metrics.metric_binding import binding_matches

# 契约指纹覆盖的载荷键（与 compiler.compile_query 的 payload 同口径）
_FINGERPRINT_KEYS = (
    "intent",
    "resolved",
    "join_plan",
    "row_scope",
    "column_policy",
    "permission_version",
    "sql",
    "params",
)


def contract_fingerprint(contract: Mapping[str, Any]) -> str:
    """按编译期同口径重算契约指纹：执行期对比存储值即可发现落库后被篡改。

    注意与 result_fingerprint（结果行哈希）是两个维度，不可互相比较。
    """
    payload = {key: contract.get(key) for key in _FINGERPRINT_KEYS}
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def semantic_bindings_stale(contract: Mapping[str, Any], current_bindings: Mapping[str, str]) -> list[str]:
    """返回语义版本已变更的指标名；契约未携带 binding 的旧指标跳过（向后兼容）。

    contract 取契约 JSON，指标定义位于 resolved.metrics[].semantic_binding；
    current_bindings 为编译期快照/库中当前 {指标名: binding} 映射。
    """
    resolved = contract.get("resolved") or {}
    metrics = resolved.get("metrics") if isinstance(resolved, Mapping) else []
    stale: list[str] = []
    for metric in metrics or []:
        if not isinstance(metric, Mapping):
            continue
        name = str(metric.get("name") or "")
        stored = str(metric.get("semantic_binding") or "")
        if not name or not stored:
            continue
        if not binding_matches(stored, current_bindings.get(name, "")):
            stale.append(name)
    return stale


def permission_version_stale(contract: Mapping[str, Any], current_version: str) -> bool:
    """权限版本变更判定（纯函数）：契约冻结时的版本与当前解析版本不一致即失效。

    旧契约未携带 permission_version 时跳过（向后兼容），新契约版本为空同样跳过，
    避免因历史数据缺字段误拒所有旧契约。
    """
    stored = str(contract.get("permission_version") or "")
    current = str(current_version or "")
    return bool(stored and current and stored != current)


def fingerprint_matches(previous: str, current: str) -> bool:
    return bool(previous and current and previous == current)


def consistency_warning(previous: str, current: str) -> str | None:
    """两次执行指纹不一致时返回可读提示，供模型在报告中标注口径漂移。"""
    if not previous or not current or previous == current:
        return None
    return f"结果指纹漂移：历史 {previous[:12]}… vs 当前 {current[:12]}…，建议核对数据口径与时间范围"
