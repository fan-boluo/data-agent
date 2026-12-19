"""工具调用前守卫（BEFORE_TOOL_CALL 唯一入口）。

执行前检查全部收敛为两个 hook：
  priority 10  tool_permission_guard  规则链（存在性/配额/路径/熔断可用性）→ deny 即 block
  priority 50  hitl_approval_guard    高风险调用挂起等人工审批；拒绝 → block；改参数 → patches

约定：
- block 的 message 由 ToolExecutor 原样回填为 tool result（让 LLM 改路而非直接失败）；
  指标口径由 ctx.data["error_class"] 标注。
- 改写参数走 ctx.patches["tool_arguments"]，由 ToolExecutor 合并后执行。
"""

from __future__ import annotations

from codegenx.ai_service.agent_runtime.tools.permission import PermissionContext, PermissionManager
from codegenx.ai_service.agent_runtime.tools.tool_approval import assess_tool_call, get_approval_gate
from codegenx.ai_service.hook import HookContext, HookDecision, HookEvent, on
from shared import log

_permission = PermissionManager()

# 路由守卫工具集（docs/问数设计.md §3.1 通道③：constraints 平台硬强制）
_RAW_SQL_TOOLS = {"execute_postgresql"}
# chat 模式禁用的数据工具面（语义层 + 契约 + raw SQL + 表探查）
_DATA_TOOLS = {
    "execute_postgresql",
    "query_metric",
    "resolve_metrics",
    "search_tables",
    "search_metrics",
    "describe_table",
    "describe_table_card",
    "describe_table_stats",
    "sample_rows",
    "list_tables",
    "find_join_path",
    "find_verified_queries",
}


@on(HookEvent.BEFORE_TOOL_CALL, name="qa_route_guard", priority=20)
async def qa_route_guard(ctx: HookContext) -> HookDecision | None:
    """问数路由守卫（v2 三路由）：按本轮 RouteDecision.constraints 硬强制工具边界（fail-closed）。

    - metric：拦截 raw SQL 与 dispatch（问数只走 query_metric 契约链路，自由 SQL 归 plan/leader）；
    - chat：拦截全部数据工具。
    拦截消息回填 tool result 引导 LLM 改路；无 RouteDecision（路由未启用）不干预。
    """
    session_state = ctx.session
    decision = getattr(session_state, "route_decision", None)
    if decision is None:
        return None
    route = str(getattr(decision, "route", "") or "")
    tool_name, _ = _tool_call_of(ctx)
    if not tool_name:
        return None

    if route == "metric" and (tool_name in _RAW_SQL_TOOLS or tool_name == "dispatch_agent"):
        ctx.data["error_class"] = "route_guard_metric"
        log.info("[tool_guard] 路由拦截（问数链路）route={} tool={}", route, tool_name)
        return HookDecision.block(
            "本轮为问数链路：请改用 query_metric（结构化 intent，自动覆盖门禁校验、"
            "行权限注入与数值合理性校验）。raw SQL 本轮不可用。"
        )
    if route == "chat" and tool_name in _DATA_TOOLS:
        ctx.data["error_class"] = "route_guard_chat"
        log.info("[tool_guard] 路由拦截（闲聊）route={} tool={}", route, tool_name)
        return HookDecision.block("本轮为闲聊直答模式，不提供数据查询能力；请直接以文本回应用户。")
    return None


def _tool_call_of(ctx: HookContext) -> tuple[str, dict]:
    tool_call = ctx.data.get("tool_call") or {}
    return str(tool_call.get("name") or ""), dict(tool_call.get("arguments") or {})


@on(HookEvent.BEFORE_TOOL_CALL, name="tool_permission_guard", priority=10)
async def tool_permission_guard(ctx: HookContext) -> HookDecision | None:
    """许可判定：命中任一规则即阻断（规则顺序见 permission.DEFAULT_RULES）。"""
    tool_name, arguments = _tool_call_of(ctx)
    if not tool_name:
        return None
    decision = _permission.check(PermissionContext(tool_name, arguments, ctx.session))
    if not decision.denied:
        return None
    ctx.data["error_class"] = decision.error_class or "permission_denied"
    log.info("[tool_guard] 阻断 tool={} class={} reason={}", tool_name, decision.error_class, decision.reason)
    return HookDecision.block(decision.reason)


@on(HookEvent.BEFORE_TOOL_CALL, name="hitl_approval_guard", priority=50)
async def hitl_approval_guard(ctx: HookContext) -> HookDecision | None:
    """HITL 闸门：高风险调用挂起等审批；拒绝回填原因，审批人改写参数则合并后执行。"""
    session_state = ctx.session
    tool_name, arguments = _tool_call_of(ctx)
    if session_state is None or not tool_name:
        return None
    risk = assess_tool_call(tool_name, arguments, session_state)
    if risk is None:
        return None

    reply = await get_approval_gate().request(
        session_state,
        {"tool_name": tool_name, **risk.to_payload()},
        context={"tool_call_id": str((ctx.data.get("tool_call") or {}).get("id") or "")},
    )
    if not (reply.answered and reply.value == "approve"):
        ctx.data["error_class"] = "approval_rejected"
        log.info("[hitl] 审批拒绝 tool={} reasons={} reason={}", tool_name, risk.reasons, reply.reason)
        reason = reply.reason or "用户拒绝了该操作。"
        if not reason.endswith(("。", "！", "？", ".", "!", "?")):
            reason += "。"
        return HookDecision.block(
            f"人工审批未通过（风险项：{'、'.join(risk.reasons)}）。"
            f"{reason}"
            "请调整方案（例如缩小扫描范围、改为只读查询、换用其他数据源）后重新执行。"
        )
    # approve_with_edit：把审批人改写后的参数交给 ToolExecutor 合并
    if reply.edited_arguments:
        ctx.patches["tool_arguments"] = dict(reply.edited_arguments)
    return None
