"""题目管理入参（前端驼峰 alias）。"""

from __future__ import annotations

from typing import Any

from pydantic import Field

from shared.schema.common import CamelBaseModel


class CaseUpdateRequest(CamelBaseModel):
    """题目编辑请求：仅正文与判定配置；任何修改置回 draft。"""

    question: str | None = None
    difficulty: str | None = None
    tables_used: list[str] | None = Field(default=None, alias="tablesUsed")
    sql_query: str | None = Field(default=None, alias="sqlQuery")
    text_config: dict[str, Any] | None = Field(default=None, alias="textConfig")


class CaseListRequest(CamelBaseModel):
    """题目分页查询入参（Query 绑定）：筛选条件 + 分页，别名按前端驼峰。"""

    status: str = ""
    answer_type: str = Field(default="", alias="answerType")
    difficulty: str = ""
    keyword: str = ""
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=200, alias="pageSize")
