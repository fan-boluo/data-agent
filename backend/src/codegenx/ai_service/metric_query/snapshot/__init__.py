"""契约与结果快照持久化子包（qa_contract / qa_snapshot 两表的操作归口）。

布局对齐 semantic/column：contract_record（DTO + ORM→DTO 转化）/
contract_repo（ORM 读写）/ contract_service（事务边界与业务语义）。repo 只做读写
不做业务判断，不对外导出；跨域调用方只用本包导出的 contract_service 用例。
"""

from codegenx.ai_service.metric_query.snapshot.contract_record import ContractRecord, orm_to_contract
from codegenx.ai_service.metric_query.snapshot.contract_service import (
    load_contract,
    load_followup_base,
    load_latest_compiled,
    save_compiled,
    save_execution,
    save_rejected,
)

__all__ = [
    "ContractRecord",
    "orm_to_contract",
    "load_contract",
    "load_latest_compiled",
    "load_followup_base",
    "save_compiled",
    "save_execution",
    "save_rejected",
]
