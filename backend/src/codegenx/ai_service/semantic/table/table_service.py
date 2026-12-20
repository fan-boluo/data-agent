"""表卡用例：meta_table 的管理端读取与维护。

数据源与 schema 的身份清单来自 db.postgres.dataset_catalog（目录驱动），
业务规则在本层（表语义保存即生效），PG 事务边界在本层；
repo 只做数据访问，HTTP 用例组装 VO。
"""

from __future__ import annotations

from codegenx.ai_service.semantic.table import table_repo
from codegenx.ai_service.semantic.table.table_vo import TableVO
from db.postgres.orm_session import session_scope
from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode


async def list_tables(datasource_id: int, keyword: str = "", schema: str = "") -> list[TableVO]:
    async with session_scope() as db:
        rows = await table_repo.list_tables(db, datasource_id, keyword, schema)
    return [
        TableVO(
            id=r.id,
            schema_name=r.schema_name,
            name=r.name,
            comment=r.comment,
            business_desc=r.business_desc,
            column_total=r.column_total,
            column_annotated=r.column_annotated,
        )
        for r in rows
    ]


async def update_table(table_id: int, comment: str, business_desc: str) -> None:
    """表语义由管理员直接维护，保存即生效：填写了注释/业务描述则置为已审核。"""
    status = "verified" if comment.strip() or business_desc.strip() else None
    async with session_scope() as db:
        if not await table_repo.update_table(db, table_id, comment, business_desc, status):
            raise BusinessException(ErrorCode.PARAMS_ERROR, f"表不存在: {table_id}")
