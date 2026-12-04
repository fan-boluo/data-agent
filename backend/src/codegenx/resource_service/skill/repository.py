"""skill 子模块 repository：平台技能表、项目技能授权表、skill↔tool 关联表的数据访问。

只做查询/写入，不判断业务规则（继承、可用性合并、降级策略都在 service 层）。
返回的 ORM 实体在会话提交后仍被读取属性，依赖 session_scope 的 expire_on_commit=False。
"""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from db.postgres.orm_session import session_scope
from db.postgres.tables import agent_params as m
from shared.models.orm_utils import utcnow

# ---------------------- 平台技能 ----------------------


async def list_skills() -> list[m.Skill]:
    """平台技能全集（按主键排序，即后台维护顺序）。"""
    async with session_scope() as session:
        return list((await session.execute(select(m.Skill).order_by(m.Skill.id))).scalars().all())


async def get_skill(skill_code: str) -> m.Skill | None:
    async with session_scope() as session:
        return await session.get(m.Skill, skill_code)


async def update_skill(skill_code: str, is_platform_enabled: bool, remark: str | None, operator_id: str | None) -> bool:
    """更新平台总开关 + 备注 + 最后操作人；技能不存在返回 False。"""
    async with session_scope() as session:
        skill = await session.get(m.Skill, skill_code)
        if skill is None:
            return False
        skill.is_platform_enabled = is_platform_enabled
        skill.remark = remark
        skill.operator_id = operator_id
        skill.updated_at = utcnow()
        return True


async def list_platform_enabled_skill_codes() -> list[str]:
    """平台已开放的技能编码（供新建项目初始化授权）。"""
    async with session_scope() as session:
        return list(
            (
                await session.execute(
                    select(m.Skill.skill_code).where(m.Skill.is_platform_enabled == True)  # noqa: E712
                )
            )
            .scalars()
            .all()
        )


# ---------------------- 项目技能授权 ----------------------


async def load_app_skill_grants(app_id: str) -> tuple[list[m.Skill], dict[str, m.AppSkill]]:
    """平台技能全集 + 该 app 的授权记录索引，单事务读取。"""
    async with session_scope() as session:
        skills = list((await session.execute(select(m.Skill).order_by(m.Skill.id))).scalars().all())
        app_skills = (await session.execute(select(m.AppSkill).where(m.AppSkill.app_id == app_id))).scalars().all()
    return skills, {s.skill_code: s for s in app_skills}


async def upsert_app_skill(
    app_id: str,
    skill_code: str,
    is_enabled: bool,
    remark: str | None,
    operator_id: str | None,
) -> None:
    """INSERT ... ON CONFLICT (app_id, skill_code) DO UPDATE。"""
    async with session_scope() as session:
        stmt = (
            insert(m.AppSkill)
            .values(
                app_id=app_id,
                skill_code=skill_code,
                is_enabled=is_enabled,
                remark=remark,
                operator_id=operator_id,
            )
            .on_conflict_do_update(
                index_elements=["app_id", "skill_code"],
                set_={
                    "is_enabled": is_enabled,
                    "remark": remark,
                    "operator_id": operator_id,
                    "updated_at": utcnow(),
                },
            )
        )
        await session.execute(stmt)


async def insert_app_skills(app_id: str, skill_codes: list[str]) -> None:
    """批量建默认授权（已存在则跳过），供新建项目初始化。"""
    if not skill_codes:
        return
    async with session_scope() as session:
        await session.execute(
            insert(m.AppSkill)
            .values([{"app_id": app_id, "skill_code": code, "is_enabled": True} for code in skill_codes])
            .on_conflict_do_nothing(index_elements=["app_id", "skill_code"])
        )


async def delete_app_skills(app_id: str) -> None:
    """删除某个项目的全部技能授权（建项目失败时补偿）。"""
    async with session_scope() as session:
        await session.execute(delete(m.AppSkill).where(m.AppSkill.app_id == app_id))


# ---------------------- skill ↔ tool 关联表（只读展示） ----------------------


async def load_skill_tool_maps() -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """全量 skill_tool_rel 的两次索引：(tool→skills, skill→tools)。"""
    async with session_scope() as session:
        rows = (await session.execute(select(m.SkillToolRel))).scalars().all()

    tool_to_skills: dict[str, list[str]] = {}
    skill_to_tools: dict[str, list[str]] = {}
    for r in rows:
        tool_to_skills.setdefault(r.tool_code, []).append(r.skill_code)
        skill_to_tools.setdefault(r.skill_code, []).append(r.tool_code)
    return tool_to_skills, skill_to_tools
