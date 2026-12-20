"""契约持久化用例：qa_contract / qa_snapshot 两表的读写归口（本域唯一带事务边界的契约存取入口）。

  - load_contract：按 id 读契约（执行 / 证据复算入口）；
  - load_latest_compiled：会话最近 1 条 compiled 契约（路由层基线信号）；
  - load_followup_base：B7 追问基线契约加载（追问链路未接线，接口保留）；
  - save_compiled / save_rejected：编译产物的成功/失败落库（rejected 留痕失败不阻断）；
  - save_execution：执行后落结果快照并回写契约结果指纹。

repo 只做读写，本层负责事务边界与留痕降级；写入载体统一为 ContractRecord
（会话身份从 QuerySession 提取，业务字段由调用方传入）。
"""

from __future__ import annotations

from typing import Any

from codegenx.ai_service.metric_query.constants import ErrorCode, QAError
from codegenx.ai_service.metric_query.query_context import QuerySession
from codegenx.ai_service.metric_query.snapshot import contract_repo
from codegenx.ai_service.metric_query.snapshot.contract_record import ContractRecord
from db.postgres.orm_session import session_scope
from shared import log


async def load_contract(contract_id: int) -> ContractRecord | None:
    """按契约 id 加载契约行；不存在返回 None（业务判断留给调用方）。"""
    async with session_scope() as db:
        return await contract_repo.load_contract(db, contract_id)


async def load_latest_compiled(session_id: str) -> ContractRecord | None:
    """会话最近 1 条 compiled 契约（路由层基线信号）；无则返回 None。"""
    async with session_scope() as db:
        recent = await contract_repo.load_recent_contract(db, session_id, k=1)
    return recent[0] if recent else None


async def load_followup_base(sess: QuerySession, datasource_name: str) -> ContractRecord:
    """加载追问基线契约：取会话最近 1 条 compiled（契约 id 已入库，无需调用方提供）。"""
    async with session_scope() as db:
        recent = await contract_repo.load_recent_contract(db, sess.session_id, datasource=datasource_name, k=1)
        row = recent[0] if recent else None
    if not row:
        raise QAError(
            ErrorCode.E_INTENT_INCOMPLETE,
            "未找到可复用的追问基线契约",
            hint="追问需要会话中已有一次成功的契约查询；首次提问请携带完整 intent（含指标）",
        )
    return row


def _record_from_session(sess: QuerySession, **fields: Any) -> ContractRecord:
    """从会话上下文提取身份四元组，与业务字段组装写入载体。"""
    return ContractRecord(
        user_id=sess.user_id,
        app_id=sess.app_id,
        session_id=sess.session_id,
        turn_id=sess.request_id,
        **fields,
    )


async def save_compiled(
    *,
    sess: QuerySession,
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
        return await contract_repo.save_contract(db, record)


async def save_rejected(
    sess: QuerySession, datasource: str, datasource_id: int, payload: dict[str, Any], error: QAError
) -> int:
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
            return await contract_repo.save_contract(db, record)
    except Exception as exc:  # noqa: BLE001 - 留痕失败不阻断
        log.warning("metric-query rejected contract persist failed (ignored): {}", exc)
        return 0


async def save_execution(*, contract_id: int, turn_id: str, row_count: int, result_fingerprint: str) -> None:
    """执行后落结果快照并回写契约结果指纹（同一短事务）；失败由调用方决定是否降级。"""
    async with session_scope() as db:
        await contract_repo.save_snapshot(
            db, contract_id=contract_id, turn_id=turn_id, row_count=row_count, result_fingerprint=result_fingerprint
        )
        await contract_repo.touch_contract_result(db, contract_id, result_fingerprint)
