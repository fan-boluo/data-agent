"""agent 子模块 repository：平台智能体手动总开关表的数据访问。

LLM 可用性实时计算与降级策略都在 service 层，本层只做查询/写入。
返回的 ORM 实体在会话提交后仍被读取属性，依赖 session_scope 的 expire_on_commit=False。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from db.postgres.orm_session import session_scope
from db.postgres.tables import agent_params as m
from shared.models.orm_utils import utcnow


async def list_agents() -> list[m.Agent]:
    """agent.agent 全量（按主键排序）。"""
    async with session_scope() as session:
        return list((await session.execute(select(m.Agent).order_by(m.Agent.id))).scalars().all())


async def list_disabled_agent_codes() -> list[str]:
    """手动全局停用的智能体编码。"""
    async with session_scope() as session:
        return list(
            (
                await session.execute(
                    select(m.Agent.agent_code).where(m.Agent.is_enabled == False)  # noqa: E712
                )
            )
            .scalars()
            .all()
        )


async def upsert_agent(
    agent_code: str,
    agent_name: str,
    description: str | None,
    is_enabled: bool,
    remark: str | None,
    operator_id: str | None,
) -> None:
    """手动总开关 + 备注 upsert（未落库的智能体首次操作时补建行）。"""
    async with session_scope() as session:
        stmt = (
            insert(m.Agent)
            .values(
                agent_code=agent_code,
                agent_name=agent_name,
                description=description,
                is_enabled=is_enabled,
                remark=remark,
                operator_id=operator_id,
            )
            .on_conflict_do_update(
                index_elements=["agent_code"],
                set_={
                    "is_enabled": is_enabled,
                    "remark": remark,
                    "operator_id": operator_id,
                    "updated_at": utcnow(),
                },
            )
        )
        await session.execute(stmt)
