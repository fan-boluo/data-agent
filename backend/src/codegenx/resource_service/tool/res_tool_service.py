"""tool 子模块 service：平台工具用例 + 项目工具授权业务规则。

对外只产出 VO 或内部判定结果；入参统一接收 Request DTO。
"""

from __future__ import annotations

from db.postgres.tables import agent_params as m
from shared import log
from shared.exceptions.error_code import ErrorCode
from shared.exceptions.throw_utils import ThrowUtils

from ..resource_schema import AppGrantUpdateRequest, AppToolGrantVO, PlatformToolVO, ToolUpdateRequest
from ..skill import res_skill_service as skill_service
from . import res_tool_repo as tool_repo

# ---------------------- 平台工具 ----------------------


async def list_platform_tools() -> list[PlatformToolVO]:
    """平台工具列表（含所属技能编码，关联表聚合）。"""
    tool_to_skills = await skill_service.map_tools_to_skill_codes()
    tools = await tool_repo.list_tools()
    return [
        PlatformToolVO(
            tool_code=t.tool_code,
            tool_name=t.tool_name,
            description=t.description,
            is_platform_enabled=t.is_platform_enabled,
            remark=t.remark,
            operator_id=t.operator_id,
            skill_codes=sorted(tool_to_skills.get(t.tool_code, [])),
            update_time=t.updated_at,
        )
        for t in tools
    ]


async def update_platform_tool(request: ToolUpdateRequest, operator_id: str | None) -> None:
    """平台工具总开关：编码非空校验 + 存在性校验。"""
    code = (request.tool_code or "").strip()
    ThrowUtils.throw_if(not code, ErrorCode.PARAMS_ERROR, "工具编码不能为空")
    updated = await tool_repo.update_tool(code, request.is_platform_enabled, request.remark, operator_id)
    ThrowUtils.throw_if(not updated, ErrorCode.NOT_FOUND_ERROR, "工具不存在")
    log.info(
        "resource-service update tool code={} enabled={} operator={}",
        code,
        request.is_platform_enabled,
        operator_id,
    )


# ---------------------- 项目工具授权 ----------------------


def _to_grant_vo(tool: m.Tool, grant: m.AppTool | None) -> AppToolGrantVO:
    """继承 + 覆写：未建项目授权记录默认继承平台开放，最终可用取两者与。"""
    app_enabled = grant.is_enabled if grant else True
    return AppToolGrantVO(
        tool_code=tool.tool_code,
        tool_name=tool.tool_name,
        description=tool.description,
        is_platform_enabled=tool.is_platform_enabled,
        is_enabled=bool(app_enabled and tool.is_platform_enabled),
        default_config=tool.default_config or {},
        override_config=(grant.override_config if grant else {}) or {},
        remark=grant.remark if grant else None,
        operator_id=grant.operator_id if grant else None,
        update_time=grant.updated_at if grant else None,
    )


async def list_app_tool_grants(app_id: str) -> list[AppToolGrantVO]:
    """项目工具授权列表：平台工具全集左连本项目的授权记录。"""
    tools, grant_map = await tool_repo.load_app_tool_grants(app_id)
    return [_to_grant_vo(t, grant_map.get(t.tool_code)) for t in tools]


async def update_app_tool_grant(request: AppGrantUpdateRequest, operator_id: str | None) -> None:
    """项目工具授权：平台已下线的工具不允许在本项目启用。"""
    code = (request.resource_code or "").strip()
    ThrowUtils.throw_if(not code, ErrorCode.PARAMS_ERROR, "工具编码不能为空")

    tool = await tool_repo.get_tool(code)
    if tool is None:
        ThrowUtils.throw(ErrorCode.NOT_FOUND_ERROR, "工具不存在")
    ThrowUtils.throw_if(
        request.is_enabled and not tool.is_platform_enabled,
        ErrorCode.PARAMS_ERROR,
        "该工具已被平台下线，无法在当前项目启用",
    )
    await tool_repo.upsert_app_tool(
        request.app_id, code, request.is_enabled, request.override_config, request.remark, operator_id
    )
    log.info(
        "resource-service update app tool grant appId={} toolCode={} enabled={} operator={}",
        request.app_id,
        code,
        request.is_enabled,
        operator_id,
    )


async def init_app_tool_grants(app_id: str) -> int:
    """按平台已开放工具建本项目的默认授权（幂等），返回初始化条数。"""
    tool_codes = await tool_repo.list_platform_enabled_tool_codes()
    await tool_repo.insert_app_tools(app_id, tool_codes)
    return len(tool_codes)


async def clear_app_tool_grants(app_id: str) -> None:
    """删除某个项目的全部工具授权（建项目失败时补偿，幂等）。"""
    await tool_repo.delete_app_tools(app_id)


# ---------------------- 运行时：不可用工具集合 ----------------------


async def get_disabled_tool_codes(app_id: str) -> set[str]:
    """返回该 app 运行时不可用的工具编码。

    规则：平台总开关关闭 或 项目显式关闭 → 不可用；未建项目授权记录默认继承平台（开放）。
    查库异常直接抛出，由调用方按 fail-close 处理（不外泄未授权的工具）。
    """
    tools, grant_map = await tool_repo.load_app_tool_grants(app_id)

    disabled: set[str] = set()
    for tool in tools:
        if not tool.is_platform_enabled:
            disabled.add(tool.tool_code)
            continue
        grant = grant_map.get(tool.tool_code)
        if grant is not None and grant.is_enabled is False:
            disabled.add(tool.tool_code)
    return disabled
