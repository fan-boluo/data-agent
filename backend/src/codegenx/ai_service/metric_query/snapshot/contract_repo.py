"""查询契约与结果快照的数据访问（ORM）。

契约保存编译产物 + 门禁报告（成功 compiled / 失败 rejected 供回放），
快照保存执行结果指纹用于一致性回归。本层只做读写，不做业务判断；
ORM → DTO 转化统一走 contract_record.orm_to_contract，读写载体均为 ContractRecord。
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from codegenx.ai_service.metric_query.snapshot.contract_record import ContractRecord, orm_to_contract
from db.postgres.tables import metric_query as mq


async def save_contract(db: AsyncSession, record: ContractRecord) -> int:
    """写入一次契约（载体 ContractRecord，写入投影排除库生成列）；成功 compiled，失败留 rejected 供回放。"""
    stmt = pg_insert(mq.QueryContract).values(**record.to_insert_values()).returning(mq.QueryContract.id)
    return int(await db.scalar(stmt))


async def load_contract(db: AsyncSession, contract_id: int) -> ContractRecord | None:
    """按契约 id 读回执行所需字段（DTO 投影）。"""
    entity = await db.get(mq.QueryContract, contract_id)
    return orm_to_contract(entity) if entity is not None else None


async def load_recent_contract(
    db: AsyncSession, session_id: str, datasource: str = "", k: int = 3
) -> list[ContractRecord]:
    """追问复用基座：同会话最近 K 条 compiled 契约（B7 需要完整复用字段）。"""
    stmt = (
        select(mq.QueryContract)
        .where(mq.QueryContract.session_id == session_id, mq.QueryContract.status == "compiled")
        .order_by(mq.QueryContract.created_at.desc())
        .limit(max(1, int(k)))
    )
    if datasource:
        stmt = stmt.where(mq.QueryContract.datasource == datasource)
    return [orm_to_contract(r) for r in (await db.scalars(stmt)).all()]


async def save_snapshot(
    db: AsyncSession,
    *,
    contract_id: int,
    turn_id: str = "",
    row_count: int = 0,
    data_version: str = "",
    result_fingerprint: str = "",
    result_ref: str = "",
) -> int:
    stmt = (
        pg_insert(mq.QuerySnapshot)
        .values(
            turn_id=turn_id,
            contract_id=contract_id,
            row_count=row_count,
            data_version=data_version,
            result_fingerprint=result_fingerprint,
            result_ref=result_ref,
        )
        .returning(mq.QuerySnapshot.id)
    )
    return int(await db.scalar(stmt))


async def touch_contract_result(db: AsyncSession, contract_id: int, result_fingerprint: str) -> None:
    """执行后把结果指纹回写契约，供一致性回归比对。"""
    await db.execute(
        sa.update(mq.QueryContract)
        .where(mq.QueryContract.id == contract_id)
        .values(result_fingerprint=result_fingerprint)
    )
