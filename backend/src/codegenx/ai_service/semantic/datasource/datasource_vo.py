"""数据源出参：仓库下拉与采集页最后采集时间、模式清单。"""

from __future__ import annotations

from datetime import datetime

from pydantic import Field

from shared.schema.common import CamelBaseModel


class DatasourceVO(CamelBaseModel):
    """仓库下拉与采集页最后采集时间。"""

    id: int
    name: str
    last_crawl_at: datetime | None = Field(default=None, alias="lastCrawlAt")


class SchemaVO(CamelBaseModel):
    """模式下拉：模式名 + 有效表数量。"""

    name: str
    table_total: int = Field(alias="tableTotal")
