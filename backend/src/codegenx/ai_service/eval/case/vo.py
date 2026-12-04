"""题目管理出参（列表/详情/导入/校验结果）。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from shared.schema.common import CamelBaseModel


class CaseListItem(CamelBaseModel):
    """题目列表项（不含 expected_result，防大结果集撑爆列表）。"""

    id: int
    dataset_id: int
    case_code: str = ""
    question: str = ""
    answer_type: str = "sql"
    db_name: str = ""
    difficulty: str = ""
    domain: str = ""
    biz_intention: str = ""
    category: list[str] | None = None
    knowledge_id: list[str] | None = None
    business_tags: list[str] | None = None
    tables_used: list[str] | None = None
    split: str = "eval"
    status: str = "draft"
    sql_query: str = ""
    sql_compare: dict[str, Any] | None = None
    efficiency: bool = False
    text_config: dict[str, Any] | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class CaseDetail(CaseListItem):
    """题目全量（含 expected_result）。"""

    expected_result: dict[str, Any] | None = None


class CasePageResponse(CamelBaseModel):
    """题目分页列表。"""

    total: int = 0
    items: list[CaseListItem] = []


class ImportResultResponse(CamelBaseModel):
    """题集导入结果（失败时 dataset_id 为空）。"""

    ok: bool
    dataset_id: int | None = None
    inserted: int = 0
    updated: int = 0
    total: int = 0
    warnings: list[str] = []
    errors: list[str] = []


class VerifyResultResponse(CamelBaseModel):
    """单题校验结果（ok=True 时 status 应为 verified）。"""

    ok: bool
    status: str = ""
    warnings: list[str] = []
    errors: list[str] = []
