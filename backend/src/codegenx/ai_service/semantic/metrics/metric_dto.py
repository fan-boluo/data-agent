"""指标卡内部 DTO：service 与 repository 之间的指标卡写入单元。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MetricWriteDTO:
    """新建时的完整口径单元；部分更新时未传字段为 None（repo 跳过）。"""

    name: str | None = None
    schema_name: str | None = None
    # 结构化度量 {field, aggregator, additive}
    expression: dict[str, object] | None = None
    synonyms: list[str] | None = None
    definition: str | None = None
    default_filters: str | None = None
    default_time_field: str | None = None
    dimensions: list[str] | None = None
    status: str | None = None
