"""skill 子模块 service：平台技能用例 + 项目技能授权业务规则。

对外只产出 VO 或内部判定结果；入参统一接收 Request DTO。
"""

from __future__ import annotations

from db.postgres.tables import agent_params as m
from shared import log
from shared.exceptions.error_code import ErrorCode
from shared.exceptions.throw_utils import ThrowUtils

from ..resource_schema import AppGrantUpdateRequest, AppSkillGrantVO, PlatformSkillVO, SkillUpdateRequest
from . import res_skill_repo as skill_repo

# ---------------------- 平台技能 ----------------------


async def list_platform_skills() -> list[PlatformSkillVO]:
    """平台技能列表（含包含的工具编码，关联表聚合）。"""
    skill_to_tools = await map_skills_to_tool_codes()
    skills = await skill_repo.list_skills()
    return [
        PlatformSkillVO(
            skill_code=s.skill_code,
            skill_name=s.skill_name,
            description=s.description,
            is_platform_enabled=s.is_platform_enabled,
            remark=s.remark,
            operator_id=s.operator_id,
            tool_codes=sorted(skill_to_tools.get(s.skill_code, [])),
            update_time=s.updated_at,
        )
        for s in skills
    ]


async def update_platform_skill(request: SkillUpdateRequest, operator_id: str | None) -> None:
    """平台技能总开关：编码非空校验 + 存在性校验。"""
    code = (request.skill_code or "").strip()
    ThrowUtils.throw_if(not code, ErrorCode.PARAMS_ERROR, "技能编码不能为空")
    updated = await skill_repo.update_skill(code, request.is_platform_enabled, request.remark, operator_id)
    ThrowUtils.throw_if(not updated, ErrorCode.NOT_FOUND_ERROR, "技能不存在")
    log.info(
        "resource-service update skill code={} enabled={} operator={}",
        code,
        request.is_platform_enabled,
        operator_id,
    )


# ---------------------- 项目技能授权 ----------------------


def _to_grant_vo(skill: m.Skill, grant: m.AppSkill | None) -> AppSkillGrantVO:
    """继承 + 覆写：未建项目授权记录默认继承平台开放，最终可用取两者与。"""
    app_enabled = grant.is_enabled if grant else True
    return AppSkillGrantVO(
        skill_code=skill.skill_code,
        skill_name=skill.skill_name,
        description=skill.description,
        is_platform_enabled=skill.is_platform_enabled,
        is_enabled=bool(app_enabled and skill.is_platform_enabled),
        remark=grant.remark if grant else None,
        operator_id=grant.operator_id if grant else None,
        update_time=grant.updated_at if grant else None,
    )


async def list_app_skill_grants(app_id: str) -> list[AppSkillGrantVO]:
    """项目技能授权列表：平台技能全集左连本项目的授权记录。"""
    skills, grant_map = await skill_repo.load_app_skill_grants(app_id)
    return [_to_grant_vo(s, grant_map.get(s.skill_code)) for s in skills]


async def update_app_skill_grant(request: AppGrantUpdateRequest, operator_id: str | None) -> None:
    """项目技能授权：平台已下线的技能不允许在本项目启用。"""
    code = (request.resource_code or "").strip()
    ThrowUtils.throw_if(not code, ErrorCode.PARAMS_ERROR, "技能编码不能为空")

    skill = await skill_repo.get_skill(code)
    if skill is None:
        ThrowUtils.throw(ErrorCode.NOT_FOUND_ERROR, "技能不存在")

    ThrowUtils.throw_if(
        request.is_enabled and not skill.is_platform_enabled,
        ErrorCode.PARAMS_ERROR,
        "该技能已被平台下线，无法在当前项目启用",
    )
    await skill_repo.upsert_app_skill(request.app_id, code, request.is_enabled, request.remark, operator_id)
    log.info(
        "resource-service update app skill grant appId={} skillCode={} enabled={} operator={}",
        request.app_id,
        code,
        request.is_enabled,
        operator_id,
    )


async def init_app_skill_grants(app_id: str) -> int:
    """按平台已开放技能建本项目的默认授权（幂等），返回初始化条数。"""
    skill_codes = await skill_repo.list_platform_enabled_skill_codes()
    await skill_repo.insert_app_skills(app_id, skill_codes)
    return len(skill_codes)


async def clear_app_skill_grants(app_id: str) -> None:
    """删除某个项目的全部技能授权（建项目失败时补偿，幂等）。"""
    await skill_repo.delete_app_skills(app_id)


# ---------------------- skill ↔ tool 关联查询（跨子包展示用） ----------------------


async def map_skills_to_tool_codes() -> dict[str, list[str]]:
    """skill_code → 包含的工具编码（平台技能列表展示）。"""
    _, skill_to_tools = await skill_repo.load_skill_tool_maps()
    return skill_to_tools


async def map_tools_to_skill_codes() -> dict[str, list[str]]:
    """tool_code → 所属的技能编码（平台工具列表展示，供 tool 子包跨包调用）。"""
    tool_to_skills, _ = await skill_repo.load_skill_tool_maps()
    return tool_to_skills


# ---------------------- 运行时：不可用技能集合 ----------------------


async def get_disabled_skill_codes(app_id: str) -> set[str]:
    """返回该 app 运行时不可用的技能编码。

    查库异常直接抛出，由调用方按 fail-close 处理（不外泄未授权的技能）。
    """
    skills, grant_map = await skill_repo.load_app_skill_grants(app_id)

    disabled: set[str] = set()
    for skill in skills:
        if not skill.is_platform_enabled:
            disabled.add(skill.skill_code)
            continue
        grant = grant_map.get(skill.skill_code)
        if grant is not None and grant.is_enabled is False:
            disabled.add(skill.skill_code)
    return disabled
