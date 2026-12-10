"""tool 子模块 repository：平台工具表与项目工具授权表的数据访问。

只做查询/写入，不判断业务规则（继承、可用性合并、降级策略都在 service 层）。
返回的 ORM 实体在会话提交后仍被读取属性，依赖 session_scope 的 expire_on_commit=False。
"""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from db.postgres.orm_session import session_scope
from db.postgres.tables import agent_params as m
from shared.models.orm_utils import utcnow

# ---------------------- 平台工具 ----------------------


async def list_tools() -> list[m.Tool]:
    """平台工具全集（按主键排序，即后台维护顺序）。"""
    async with session_scope() as session:
        return list((await session.execute(select(m.Tool).order_by(m.Tool.id))).scalars().all())


async def get_tool(tool_code: str) -> m.Tool | None:
    async with session_scope() as session:
        return await session.get(m.Tool, tool_code)


async def update_tool(tool_code: str, is_platform_enabled: bool, remark: str | None, operator_id: str | None) -> bool:
    """更新平台总开关 + 备注 + 最后操作人；工具不存在返回 False。"""
    async with session_scope() as session:
        tool = await session.get(m.Tool, tool_code)
        if tool is None:
            return False
        tool.is_platform_enabled = is_platform_enabled
        tool.remark = remark
        tool.operator_id = operator_id
        tool.updated_at = utcnow()
        return True


async def list_platform_enabled_tool_codes() -> list[str]:
    """平台已开放的工具编码（供新建项目初始化授权）。"""
    async with session_scope() as session:
        return list(
            (
                await session.execute(
                    select(m.Tool.tool_code).where(m.Tool.is_platform_enabled == True)  # noqa: E712
                )
            )
            .scalars()
            .all()
        )


# ---------------------- 项目工具授权 ----------------------


async def load_app_tool_grants(app_id: str) -> tuple[list[m.Tool], dict[str, m.AppTool]]:
    """平台工具全集 + 该 app 的授权记录索引，单事务读取。

    service 据此计算"继承平台 / 项目覆写"后的最终开关。
    """
    async with session_scope() as session:
        tools = list((await session.execute(select(m.Tool).order_by(m.Tool.id))).scalars().all())
        app_tools = (await session.execute(select(m.AppTool).where(m.AppTool.app_id == app_id))).scalars().all()
    return tools, {at.tool_code: at for at in app_tools}


async def upsert_app_tool(
    app_id: str,
    tool_code: str,
    is_enabled: bool,
    override_config: dict | None,
    remark: str | None,
    operator_id: str | None,
) -> None:
    """INSERT ... ON CONFLICT (app_id, tool_code) DO UPDATE。"""
    async with session_scope() as session:
        stmt = (
            insert(m.AppTool)
            .values(
                app_id=app_id,
                tool_code=tool_code,
                is_enabled=is_enabled,
                override_config=override_config or {},
                remark=remark,
                operator_id=operator_id,
            )
            .on_conflict_do_update(
                index_elements=["app_id", "tool_code"],
                set_={
                    "is_enabled": is_enabled,
                    "override_config": override_config or {},
                    "remark": remark,
                    "operator_id": operator_id,
                    "updated_at": utcnow(),
                },
            )
        )
        await session.execute(stmt)


async def insert_app_tools(app_id: str, tool_codes: list[str]) -> None:
    """批量建默认授权（已存在则跳过），供新建项目初始化。"""
    if not tool_codes:
        return
    async with session_scope() as session:
        await session.execute(
            insert(m.AppTool)
            .values([{"app_id": app_id, "tool_code": code, "is_enabled": True} for code in tool_codes])
            .on_conflict_do_nothing(index_elements=["app_id", "tool_code"])
        )


async def delete_app_tools(app_id: str) -> None:
    """删除某个项目的全部工具授权（建项目失败时补偿）。"""
    async with session_scope() as session:
        await session.execute(delete(m.AppTool).where(m.AppTool.app_id == app_id))
