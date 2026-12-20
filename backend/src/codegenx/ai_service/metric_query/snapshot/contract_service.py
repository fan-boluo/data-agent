"""契约服务层：契约行的加载与落库（query_service 之外复用的契约操作都放这里）。

从 query_service 下沉的职责：
  - load_followup_base：B7 追问基线契约加载（契约已入库，按会话查最近 1 条 compiled）；
  - save_compiled / save_rejected：编译产物的成功/失败落库（独立短事务，失败留痕不阻断）。
repo 只做读写，本层补齐业务语义（fail-closed 提示、留痕降级），写入载体统一为
ContractRecord（会话身份从 sess 提取，业务字段由调用方传入）。
"""

from __future__ import annotations

from typing import Any

from codegenx.ai_service.metric_query.constants import ErrorCode, QAError
from codegenx.ai_service.metric_query.snapshot import contract_repo as snapshot_repo
from codegenx.ai_service.metric_query.snapshot.contract_record import ContractRecord
from db.postgres.orm_session import session_scope
from shared import log


async def load_followup_base(sess: Any, datasource_name: str) -> ContractRecord:
    """加载追问基线契约：取会话最近 1 条 compiled（契约 id 已入库，无需调用方提供）。"""
    async with session_scope() as db:
        recent = await snapshot_repo.load_recent_contract(
            db, str(getattr(sess, "session_id", "") or ""), datasource=datasource_name, k=1
        )
        row = recent[0] if recent else None
    if not row:
        raise QAError(
            ErrorCode.E_INTENT_INCOMPLETE,
            "未找到可复用的追问基线契约",
            hint="追问需要会话中已有一次成功的契约查询；首次提问请携带完整 intent（含指标）",
        )
    return row


def _record_from_session(sess: Any, **fields: Any) -> ContractRecord:
    """从会话上下文提取身份四元组，与业务字段组装写入载体。"""
    return ContractRecord(
        user_id=str(getattr(sess, "user_id", "") or ""),
        app_id=str(getattr(sess, "app_id", "") or ""),
        session_id=str(getattr(sess, "session_id", "") or ""),
        turn_id=str(getattr(sess, "request_id", "") or ""),
        **fields,
    )


async def save_compiled(
    *,
    sess: Any,
    datasource_id: int,
    datasource: str,
    intent: dict[str, Any],
    contract: dict[str, Any],
    sql: str,
    params: list[Any],
    gate_report: list[Any],
) -> int:
    """编译成功的契约落库（独立短事务），返回契约 id。"""
    record = _record_from_session(
        sess,
        datasource_id=datasource_id,
        datasource=datasource,
        intent_json=intent,
        contract_json=contract,
        resolved_sql=sql,
        params=params,
        gate_report=gate_report,
        status="compiled",
    )
    async with session_scope() as db:
        return await snapshot_repo.save_contract(db, record)


async def save_rejected(sess: Any, datasource: str, datasource_id: int, payload: dict[str, Any], error: QAError) -> int:
    """失败契约留痕，便于回放与门禁统计；落库异常不影响错误返回。"""
    record = _record_from_session(
        sess,
        datasource_id=datasource_id,
        datasource=datasource,
        intent_json=payload,
        gate_report=getattr(error.gate_report, "to_list", lambda: [])(),
        status="rejected",
        error_code=error.code.value,
    )
    try:
        async with session_scope() as db:
            return await snapshot_repo.save_contract(db, record)
    except Exception as exc:  # noqa: BLE001 - 留痕失败不阻断
        log.warning("metric-query rejected contract persist failed (ignored): {}", exc)
        return 0
