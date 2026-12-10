"""项目授权跨子包编排：一次返回 tool + skill 授权，新建项目时初始化默认授权。

本身没有数据表与 repository，只组合 tool / skill 两个子包的用例。
"""

from __future__ import annotations

from shared import log

from ..resource_schema import AppGrantListVO
from ..skill import res_skill_service as skill_service
from ..tool import res_tool_service as tool_service


async def list_app_grants(app_id: str) -> AppGrantListVO:
    """项目授权页：工具 + 技能两份授权列表一次返回。"""
    return AppGrantListVO(
        tools=await tool_service.list_app_tool_grants(app_id),
        skills=await skill_service.list_app_skill_grants(app_id),
    )


async def init_app_grants(app_id: str) -> None:
    """新建项目时按平台已开放资源复制一份默认授权（幂等，已存在则跳过）。"""
    tool_count = await tool_service.init_app_tool_grants(app_id)
    skill_count = await skill_service.init_app_skill_grants(app_id)
    log.info(
        "resource-service init app grants appId={} tools={} skills={}",
        app_id,
        tool_count,
        skill_count,
    )


async def remove_app_grants(app_id: str) -> None:
    """清空某个项目的全部授权，供建项目失败时补偿（幂等）。"""
    await tool_service.clear_app_tool_grants(app_id)
    await skill_service.clear_app_skill_grants(app_id)
    log.warning("resource-service remove app grants appId={}", app_id)
