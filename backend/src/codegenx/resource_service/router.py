"""平台资源与项目授权路由。

- /params/tool|skill/*  ：管理员维护平台资源（全局总开关 + 备注）
- /params/agent/*       ：管理员维护平台智能体（手动总开关）
- /params/app/grant/*   ：App owner/admin 在平台已开放范围内开关本 App 的授权、覆写配置

职责边界：本文件只做路由、鉴权、入参校验与统一响应包装；
业务规则与 VO 组装在 tool / skill / agent 的 service 层，跨子包编排在 grant_service。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from codegenx.app_service import require_manager
from codegenx.gateway.middleware.auth import require_login, require_role
from codegenx.gateway.middleware.jwt_auth import JWTUser
from codegenx.resource_service.agent import res_agent_service as agent_service
from codegenx.resource_service.grant import service as grant_service
from codegenx.resource_service.resource_schema import (
    AgentUpdateRequest,
    AppGrantListVO,
    AppGrantUpdateRequest,
    PlatformAgentVO,
    PlatformSkillVO,
    PlatformToolVO,
    SkillUpdateRequest,
    ToolUpdateRequest,
)
from codegenx.resource_service.skill import res_skill_service as skill_service
from codegenx.resource_service.tool import res_tool_service as tool_service
from codegenx.user_service.role.role_enum import UserRole
from db.postgres.orm_session import get_db_session
from db.postgres.tables.platform import App
from shared.exceptions.error_code import ErrorCode
from shared.exceptions.throw_utils import ThrowUtils
from shared.schema.common import BaseResponse
from shared.utils.result_utils import success

router = APIRouter(prefix="/params", tags=["params"])


# ---------------------- 公共：app manager 守卫 ----------------------


async def _require_app_manager(db: AsyncSession, app_id: str, login_user: JWTUser) -> None:
    """校验登录用户是该项目 owner/管理员（无返回值的守卫，供各授权端点前置调用）。"""
    ThrowUtils.throw_if(not app_id, ErrorCode.PARAMS_ERROR, "应用 ID 错误")
    app = await db.get(App, app_id)
    if app is None:
        ThrowUtils.throw(ErrorCode.NOT_FOUND_ERROR, "应用不存在")

    await require_manager(db, app, login_user)


# ====================================================================
# 平台工具（管理员）
# ====================================================================


@router.get("/tool/list", response_model=BaseResponse[list[PlatformToolVO]])
async def list_platform_tools(
    current_user: JWTUser = Depends(require_role(UserRole.ADMIN)),
) -> BaseResponse[list[PlatformToolVO]]:
    return success(await tool_service.list_platform_tools())


@router.post("/tool/update", response_model=BaseResponse[bool])
async def update_platform_tool(
    request: ToolUpdateRequest,
    current_user: JWTUser = Depends(require_role(UserRole.ADMIN)),
) -> BaseResponse[bool]:
    await tool_service.update_platform_tool(request, current_user.user_id)
    return success(True)


# ====================================================================
# 平台技能（管理员）
# ====================================================================


@router.get("/skill/list", response_model=BaseResponse[list[PlatformSkillVO]])
async def list_platform_skills(
    current_user: JWTUser = Depends(require_role(UserRole.ADMIN)),
) -> BaseResponse[list[PlatformSkillVO]]:
    return success(await skill_service.list_platform_skills())


@router.post("/skill/update", response_model=BaseResponse[bool])
async def update_platform_skill(
    request: SkillUpdateRequest,
    current_user: JWTUser = Depends(require_role(UserRole.ADMIN)),
) -> BaseResponse[bool]:
    await skill_service.update_platform_skill(request, current_user.user_id)
    return success(True)


# ====================================================================
# 平台智能体（管理员，全局层）
# ====================================================================


@router.get("/agent/list", response_model=BaseResponse[list[PlatformAgentVO]])
async def list_platform_agents(
    current_user: JWTUser = Depends(require_role(UserRole.ADMIN)),
) -> BaseResponse[list[PlatformAgentVO]]:
    # 每次进入页面实时重算：模型链全部熔断打开 → isAvailable=false
    return success(await agent_service.list_agents())


@router.post("/agent/update", response_model=BaseResponse[bool])
async def update_platform_agent(
    request: AgentUpdateRequest,
    current_user: JWTUser = Depends(require_role(UserRole.ADMIN)),
) -> BaseResponse[bool]:
    # 可用性拦截由前端做；这里只落手动开关与备注
    await agent_service.update_agent(request, current_user.user_id)
    return success(True)


# ====================================================================
# 项目授权（owner/admin）：tool + skill 聚合
# ====================================================================


@router.get("/app/grant/list", response_model=BaseResponse[AppGrantListVO])
async def list_app_grants(
    app_id: str = Query(alias="appId"),
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[AppGrantListVO]:
    await _require_app_manager(db, app_id, current_user)
    return success(await grant_service.list_app_grants(app_id))


@router.post("/app/grant/update", response_model=BaseResponse[bool])
async def update_app_grant(
    request: AppGrantUpdateRequest,
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[bool]:
    await _require_app_manager(db, request.app_id, current_user)

    if request.resource_type == "tool":
        await tool_service.update_app_tool_grant(request, current_user.user_id)
    else:
        await skill_service.update_app_skill_grant(request, current_user.user_id)
    return success(True)
