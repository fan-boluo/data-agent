"""指标定义稳定版本哈希（semanticBinding，《语义层设计》§3/§6）。

口径定义字段的确定性 JSON → sha256；治理字段（status/owner/version/时间戳/
embedding/semantic_binding 自身）不进哈希——状态切换不应让已编译契约失效。

生成结果写入 meta_metric.semantic_binding，随指标卡进编译期快照与契约指纹；
执行前与库中当前值比对，不一致即 E_SEMANTIC_STALE，要求重编译。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

# 口径定义字段白名单：仅这些字段变化才要求重编译
BINDING_FIELDS: tuple[str, ...] = (
    "datasource_id",
    "name",
    "schema_name",
    "table_name",
    "definition",
    "expression",
    "formula",
    "default_filters",
    "default_time_field",
    "dimensions",
    "synonyms",
    "is_additive",
    "unit",
    "output_format",
    "effective_from",
    "family_id",
    "discriminator",
    "confusable_with",
    "examples",
    "source_type",
    "grain",
)


def compute_semantic_binding(definition: Mapping[str, Any]) -> str:
    """按字段白名单生成稳定哈希；相同口径恒定输出，不同口径必然不同。"""
    payload = {key: definition.get(key) for key in BINDING_FIELDS if definition.get(key) is not None}
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def metric_definition(entity: Any) -> dict[str, Any]:
    """从指标卡实体抽取口径定义（按白名单），供生成与校验共用同一投影。"""
    return {key: getattr(entity, key, None) for key in BINDING_FIELDS}


def binding_matches(stored: str, expected: str) -> bool:
    """空绑定（旧数据/未生成）不参与校验，避免历史指标全部失效。"""
    if not stored or not expected:
        return True
    return stored == expected
