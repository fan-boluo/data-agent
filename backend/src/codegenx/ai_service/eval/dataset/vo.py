"""题集 + 版本管理出参（snake_case 字段与 repo 返回一致，不改变线上响应协议）。"""

from datetime import datetime
from typing import Any

from shared.schema.common import CamelBaseModel


class DatasetResponse(CamelBaseModel):
    """题集信息；列表接口附带题数统计，单详情/新建/编辑无统计字段。"""

    id: int
    name: str
    description: str = ""
    created_at: datetime | None = None
    case_total: int | None = None
    case_verified: int | None = None


class DatasetVersionResponse(CamelBaseModel):
    """题集版本信息。"""

    id: int
    dataset_id: int
    version_no: int
    case_count: int = 0
    source: str = "manual"
    remark: str = ""
    created_at: datetime | None = None


class VersionDiffSummary(CamelBaseModel):
    """版本 diff 统计。"""

    added: int = 0
    removed: int = 0
    changed: int = 0
    unchanged: int = 0


class VersionDiffResponse(CamelBaseModel):
    """版本 diff：base 为基准版本，target 为目标版本或当前草稿（draft=True）。"""

    base: dict[str, Any]
    target: dict[str, Any]
    added: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    changed: list[dict[str, Any]] = []
    summary: VersionDiffSummary
