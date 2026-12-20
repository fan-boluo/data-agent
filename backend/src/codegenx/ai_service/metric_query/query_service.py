"""问数一步用例：入口校验 → 意图解析 → 编译 → 列口径推导 → 执行。

本模块只做流水线编排，各阶段实现在：intention（意图）、compile_service（编译）、
verify（列口径推导与结果验算）、execute（执行）。工具壳（tools/metric.py）只做参数
提取与 ToolResult 转化；数据源由平台按会话解析（session_state.current_ds），不向模型开放。
qa 总开关、数据源非空、intent 校验失败与门禁拒绝均以结构化结果早失败返回。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from codegenx.ai_service.agent_runtime.runtime_state import RuntimeSessionState
from codegenx.ai_service.metric_query.compile_service import compile_query
from codegenx.ai_service.metric_query.constants import ErrorCode, QAError
from codegenx.ai_service.metric_query.execute.execute_service import execute_query
from codegenx.ai_service.metric_query.intention.intent import QueryIntent
from codegenx.ai_service.metric_query.query_context import QuerySession
from codegenx.ai_service.metric_query.query_dto import QueryMetricOutcome
from codegenx.ai_service.metric_query.verify.sanity import derive_sanity_columns
from codegenx.ai_service.utils.config import config


def _parse_intent(raw: Any) -> QueryIntent:
    """意图解析 + 完整性校验（G1）；任何解析失败统一转 QAError。"""
    try:
        intent = QueryIntent.parse(raw)
        intent.check_completeness()
    except QAError:
        raise
    except Exception as exc:  # noqa: BLE001 - 载荷非结构化 JSON 等硬错误
        raise QAError(ErrorCode.E_INTENT_INCOMPLETE, f"intent 解析失败: {exc}") from exc
    return intent


async def run_query_metric(params: Mapping[str, Any], session_state: RuntimeSessionState | None) -> QueryMetricOutcome:
    """问数一步用例：入口校验 → intent 解析 → 编译（全门禁 + 落库）→ 列口径推导 → 执行。"""
    payload = params if isinstance(params, Mapping) else {}
    claims = payload.get("claims")
    if not isinstance(claims, list):
        claims = None

    # 入口前置校验（早失败，不进入解析/编译链路）：qa 总开关 → 数据源非空
    if not config.qa.enabled:
        return QueryMetricOutcome(disabled=True)
    sess = QuerySession.from_state(session_state)
    if not sess.current_ds:
        return QueryMetricOutcome(
            error=QAError(ErrorCode.E_INTENT_INCOMPLETE, "未选择数据集，无法构建查询契约")
        )

    try:
        intent = _parse_intent(payload.get("intent"))
    except QAError as exc:
        return QueryMetricOutcome(error=exc)

    compile_result = await compile_query(intent, sess)
    if not compile_result.ok:
        return QueryMetricOutcome(
            disabled=compile_result.disabled,
            disabled_message=compile_result.disabled_message,
            compile=compile_result,
            error=compile_result.error,
        )

    # G12/C1 列口径由编译期 card_info 推导，执行侧零二次加载语义层
    ratio_columns, count_columns = derive_sanity_columns(compile_result.metric_names, compile_result.card_info)
    execution = await execute_query(
        compile_result.contract_id,
        sess,
        claims=claims,
        ratio_columns=ratio_columns,
        count_columns=count_columns,
        additive_map={name: bool(info.get("is_additive", True)) for name, info in compile_result.card_info.items()},
    )
    return QueryMetricOutcome(ok=execution.ok, compile=compile_result, execution=execution)
