"""查询契约 DTO 与 ORM→DTO 转化归口（qa_contract 表的结构化载体）。

契约行此前以裸 dict 在各层间传递（row["status"]、row.get("contract_json")），
字段拼写错误无法在静态期发现；统一收敛为 ContractRecord 后：

- 读侧：load_contract / load_recent_contract 的返回载体；
- 写侧：save_contract 的入参载体（model_dump 时排除库生成的 id/created_at）；
- orm_to_contract：唯一的 ORM → DTO 转化方法（repo 不再维护列名清单，
  按 ORM 属性整体校验；JSONB 空值/异型由字段校验器兜底）。

intent_json / contract_json / params / gate_report 为 JSONB 原始载荷，
内部结构（resolved / fingerprint / user_id 等）由消费方按需读取，DTO 不拆。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from db.postgres.tables import metric_query as mq

# 库生成列（自增主键 / 创建时间）：写入时排除，读侧随 ORM 属性自然带出
DB_GENERATED_FIELDS = ("id", "created_at")


class ContractRecord(BaseModel):
    """query_contract 表行载体（读侧返回 + 写侧入参，读写同构）。"""

    model_config = ConfigDict(extra="ignore", from_attributes=True)

    id: int = 0
    user_id: str = ""
    app_id: str = ""
    session_id: str = ""
    turn_id: str = ""
    datasource_id: int = 0
    datasource: str = ""
    status: str = ""  # compiled / rejected
    error_code: str = ""
    resolved_sql: str = ""
    result_fingerprint: str = ""
    created_at: datetime | None = None
    intent_json: dict[str, Any] = Field(default_factory=dict)
    contract_json: dict[str, Any] = Field(default_factory=dict)
    params: list[Any] = Field(default_factory=list)
    gate_report: list[Any] = Field(default_factory=list)

    # JSONB 列空值/异型兜底（ORM 属性与裸 dict 两种来源统一处理）
    @field_validator("intent_json", "contract_json", mode="before")
    @classmethod
    def _jsonb_object(cls, value: Any) -> dict[str, Any]:
        return value if isinstance(value, dict) else {}

    @field_validator("params", "gate_report", mode="before")
    @classmethod
    def _jsonb_array(cls, value: Any) -> list[Any]:
        return value if isinstance(value, list) else []

    def to_insert_values(self) -> dict[str, Any]:
        """写侧投影：model_dump 并排除库生成列（id/created_at）。"""
        return self.model_dump(exclude=set(DB_GENERATED_FIELDS))


def orm_to_contract(entity: mq.QueryContract) -> ContractRecord:
    """唯一的 ORM → DTO 转化：按模型属性整体校验（from_attributes），无列名清单。"""
    return ContractRecord.model_validate(entity)
