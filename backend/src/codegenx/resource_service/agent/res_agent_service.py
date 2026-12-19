"""agent 子模块 service：平台智能体管理 + 运行时可用性实时计算。

实际可用 = agent.agent.is_enabled（管理员手动总开关） ∧ 模型链存在未熔断模型。
LLM 可用性实时读取各模型 CircuitBreaker，不落库；
运行时判定按 fail-close：无法读取手动开关时视为全部不可用。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from db.postgres.tables import agent_params as m
from shared import log
from shared.exceptions.error_code import ErrorCode
from shared.exceptions.throw_utils import ThrowUtils

from ..resource_schema import AgentModelStateVO, AgentUpdateRequest, PlatformAgentVO
from . import res_agent_repo

if TYPE_CHECKING:
    from codegenx.ai_service.agents.manager.agent_registry import AgentSpec


def _model_chain(spec: AgentSpec | None) -> list[str]:
    """从规格的类属性 agent_config 取模型链（主模型 + fallback）。"""
    cfg = getattr(spec.cls, "agent_config", None) if spec is not None and spec.cls else None
    return [str(m).strip() for m in (getattr(cfg, "resolved_model_name_chain", None) or []) if str(m or "").strip()]


def _llm_availability(chain: list[str]) -> tuple[bool, str, list[AgentModelStateVO]]:
    """链上任一模型熔断器未打开即可用；返回 (可用, 不可用原因, 各模型状态)。"""
    from codegenx.ai_service.llm.resilience import get_breaker

    if not chain:
        return False, "未配置模型链", []
    models: list[AgentModelStateVO] = []
    for model in chain:
        try:
            breaker = get_breaker(model)
            is_open = breaker.is_open()
            state = "open" if is_open else ("half_open" if breaker.state == "open" else breaker.state)
        except Exception:
            # 熔断器自身异常不当成模型不可用（fail open）
            is_open, state = False, "unknown"
        models.append(AgentModelStateVO(model=model, state=state, available=not is_open))
    available = any(m.available for m in models)
    return available, ("" if available else "模型链全部熔断打开，等待冷却恢复"), models


def _all_specs() -> list[AgentSpec]:
    from codegenx.ai_service.system_app import get_app

    return get_app().agents.all_specs()


async def _agent_row_map() -> dict[str, m.Agent]:
    """agent.agent 行按 agent_code 索引；查库失败降级为空（视为全部未落库，默认启用）。"""
    try:
        rows = await res_agent_repo.list_agents()
    except Exception as exc:
        log.debug("resource-service load agent rows failed error={}", exc)
        return {}
    return {row.agent_code: row for row in rows}


# ---------------------- 平台智能体管理 ----------------------


async def list_agents() -> list[PlatformAgentVO]:
    """平台资源页：注册表规格 + DB 手动开关 + 实时 LLM 可用性（每次进入页面即重算）。"""
    row_map = await _agent_row_map()
    result = []
    for spec in _all_specs():
        row = row_map.get(spec.name)
        available, reason, models = _llm_availability(_model_chain(spec))
        result.append(
            PlatformAgentVO(
                agent_code=spec.name,
                agent_name=(row.agent_name if row else None) or spec.name,
                role=spec.role,
                description=(row.description if row else None) or spec.desc,
                is_enabled=bool(row.is_enabled) if row else True,  # 未落库默认启用
                is_available=available,
                unavailable_reason=reason,
                models=models,
                remark=row.remark if row else None,
                operator_id=row.operator_id if row else None,
                update_time=row.updated_at if row else None,
            )
        )
    return result


async def update_agent(request: AgentUpdateRequest, operator_id: str | None) -> None:
    """更新手动总开关 + 备注；编码未注册视为不存在。"""
    agent_code = (request.agent_code or "").strip()
    ThrowUtils.throw_if(not agent_code, ErrorCode.PARAMS_ERROR, "智能体编码不能为空")

    specs = {spec.name: spec for spec in _all_specs()}
    spec = specs.get(agent_code)
    if spec is None:
        ThrowUtils.throw(ErrorCode.NOT_FOUND_ERROR, "智能体未注册")

    existing = (await _agent_row_map()).get(agent_code)
    await res_agent_repo.upsert_agent(
        agent_code=agent_code,
        agent_name=str((existing.agent_name if existing else None) or spec.name),
        description=(existing.description if existing else None) or spec.desc,
        is_enabled=request.is_enabled,
        remark=request.remark,
        operator_id=operator_id,
    )


# ---------------------- 运行时可用性 ----------------------


async def get_unavailable_agent_names() -> dict[str, str]:
    """运行时可用性快照：agent name → 不可用原因；可用的不在结果中。

    供 leader 构建可派发清单、dispatch_agent 执行前拦截使用，每次调用实时计算。
    """
    try:
        specs = _all_specs()
    except Exception:
        return {}  # 注册表未初始化：无智能体可派发，清单自然为空

    try:
        disabled = set(await res_agent_repo.list_disabled_agent_codes())
    except Exception as exc:
        # fail-close：无法读取手动开关时全部视为不可用，避免停用的智能体被派发
        log.warning("resource-service load disabled agents failed error={}", exc)
        return {spec.name: "可用性状态查询失败" for spec in specs}

    unavailable: dict[str, str] = {}
    for spec in specs:
        if spec.name in disabled:
            unavailable[spec.name] = "已被管理员全局停用"
            continue
        available, reason, _ = _llm_availability(_model_chain(spec))
        if not available:
            unavailable[spec.name] = reason
    return unavailable
