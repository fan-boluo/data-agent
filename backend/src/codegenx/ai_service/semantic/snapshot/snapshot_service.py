"""编译期元数据快照用例：为指标查询门禁提供数据源级只读快照。

PG 事务边界在本层（session_scope），repository 只负责查询与 DTO 组装。
"""

from __future__ import annotations

from codegenx.ai_service.semantic.semantic_meta import SemanticMeta
from codegenx.ai_service.semantic.snapshot import snapshot_repo
from db.postgres.orm_session import session_scope


async def load_meta(datasource_id: int, datasource: str) -> SemanticMeta:
    async with session_scope() as db:
        return await snapshot_repo.load_meta(db, datasource_id, datasource)
