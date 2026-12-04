"""评测任务入参（前端驼峰 alias）。"""

from __future__ import annotations

from pydantic import Field

from shared.schema.common import CamelBaseModel


class RunCreateRequest(CamelBaseModel):
    """新建评测任务：datasetId 与 datasetName 二选一，limit=0 为全量。

    datasetVersionId 为空表示按当前草稿题集执行（存量口径）。
    """

    dataset_id: int | None = Field(default=None, alias="datasetId")
    dataset_name: str | None = Field(default=None, alias="datasetName")
    dataset_version_id: int | None = Field(default=None, alias="datasetVersionId")
    name: str = ""
    baseline_run_id: int | None = Field(default=None, alias="baselineRunId")
    limit: int = Field(default=0, ge=0)
