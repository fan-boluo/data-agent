"""采集中管理端出参：采集统计摘要（前端驼峰）。"""

from __future__ import annotations

from pydantic import Field

from shared.schema.common import CamelBaseModel


class CrawlSummaryVO(CamelBaseModel):
    schemas: int
    tables: int
    columns: int
    fk_relations: int = Field(alias="fkRelations")
    skipped_tables: int = Field(default=0, alias="skippedTables")
