"""采集入参：按数据集触发 catalog 同步（前端驼峰 alias）。"""

from __future__ import annotations

from pydantic import Field

from shared.schema.common import CamelBaseModel


class CrawlRequest(CamelBaseModel):
    """datasource 为数据集目录中的库名（如 business）；schema 为空时采集该库登记的全部 schema。"""

    datasource: str
    schema_name: str = Field(default="", alias="schema")
