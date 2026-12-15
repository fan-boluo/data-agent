"""关系边用例：meta_relation 的核验维护 + 编译期 verified 边读取。

业务规则（批量核验）在本层，PG 事务边界在本层；repo 只做数据访问，
HTTP 用例组装 VO；编译期方法返回 RelationEdge 供 JOIN 规划与白名单合并。
"""

from __future__ import annotations

from codegenx.ai_service.semantic.relation import relation_repo
from codegenx.ai_service.semantic.relation.relation_vo import RelationVO
from codegenx.ai_service.semantic.semantic_meta import QueryWhitelist, RelationEdge
from db.postgres.orm_session import session_scope
from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode


async def list_relations(datasource_id: int, schema: str = "") -> list[RelationVO]:
    async with session_scope() as db:
        rows = await relation_repo.list_relations(db, datasource_id, schema)
    return [
        RelationVO(
            id=r.id,
            rel_type=r.rel_type,
            confidence=r.confidence,
            verified=r.verified,
            from_schema=r.from_schema,
            from_table=r.from_table,
            from_columns=r.from_columns,
            to_schema=r.to_schema,
            to_table=r.to_table,
            to_columns=r.to_columns,
        )
        for r in rows
    ]


async def set_relation_verified(relation_id: int, verified: bool) -> None:
    async with session_scope() as db:
        if not await relation_repo.set_relation_verified(db, relation_id, verified):
            raise BusinessException(ErrorCode.PARAMS_ERROR, f"关系边不存在: {relation_id}")


async def batch_set_relation_verified(datasource_id: int, verified: bool, relation_ids: list[int] | None = None) -> int:
    """批量核验关系边，返回命中行数（0 表示数据源无关系边）。"""
    async with session_scope() as db:
        return await relation_repo.batch_set_relation_verified(db, datasource_id, verified, relation_ids)


async def verified_edges(datasource_id: int) -> list[RelationEdge]:
    """verified 关系边（JOIN 规划）。"""
    async with session_scope() as db:
        return await relation_repo.verified_edges(db, datasource_id)


async def query_whitelist(datasource_id: int) -> QueryWhitelist:
    """T3 白名单的关系边侧（与列侧 QueryWhitelist 合并）。"""
    async with session_scope() as db:
        return await relation_repo.whitelist_tables(db, datasource_id)
