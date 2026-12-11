"""表信息用例：表/列/关系边的管理端读取与维护。

数据源与 schema 的身份清单来自 db.postgres.dataset_catalog（目录驱动），
meta_datasource / meta_schema 只承载采集派生数据与 FK 锚点；
业务规则在本层（角色与值域校验、表语义保存即生效），PG 事务边界在本层；
repo 只做数据访问，HTTP 用例组装 VO。
"""

from __future__ import annotations

from codegenx.ai_service.semantic.catalog import catalog_repo
from codegenx.ai_service.semantic.catalog.catalog_vo import (
    ColumnOptionVO,
    ColumnVO,
    DatasourceVO,
    RelationVO,
    SchemaVO,
    TableVO,
)
from db.postgres import dataset_catalog
from db.postgres.orm_session import session_scope
from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode

# 列语义角色：与 meta_column.role 的 CHECK 约束/注释一致（dimension/measure/time/key/unknown）
_COLUMN_ROLES: set[str] = {"unknown", "dimension", "measure", "time", "key"}


def _check_role(role: str) -> str:
    if role not in _COLUMN_ROLES:
        raise BusinessException(ErrorCode.PARAMS_ERROR, f"非法列角色: {role}")
    return role


def _check_domain(value: object) -> object:
    """值域只接受列表（枚举）或映射（标准值→同义词）。"""
    if value is not None and not isinstance(value, (list, dict)):
        raise BusinessException(ErrorCode.PARAMS_ERROR, "valueDomain 必须是数组或对象")
    return value


async def list_datasources() -> list[DatasourceVO]:
    """仓库清单：身份来自数据集目录（按库去重），列表时幂等登记 meta_datasource 行。

    未采集的数据源也出现在管理端（可触发首次采集），DB 只反查最近采集时间；
    行 id 作为前端后续接口的 datasourceId 与采集派生数据的 FK 锚点。
    """
    db_names = sorted({d.db for d in dataset_catalog.list_datasets()})
    async with session_scope() as db:
        ids = {name: await catalog_repo.ensure_datasource(db, name) for name in db_names}
        last_crawl = await catalog_repo.last_crawl_by_datasource(db)
    return [DatasourceVO(id=ids[name], name=name, last_crawl_at=last_crawl.get(name)) for name in db_names]


async def list_schemas(datasource_id: int) -> list[SchemaVO]:
    """schema 清单：身份来自数据集目录（未采集的显示 0 表），DB 只反查已采集表数。"""
    async with session_scope() as db:
        entity = await catalog_repo.get_datasource(db, datasource_id)
        if entity is None:
            return []
        crawled = await catalog_repo.table_total_by_schema(db, entity.name)
    return [
        SchemaVO(name=dataset.schema, table_total=crawled.get(dataset.schema, 0))
        for dataset in dataset_catalog.list_schemas_of(entity.name)
    ]


async def list_tables(datasource_id: int, keyword: str = "", schema: str = "") -> list[TableVO]:
    async with session_scope() as db:
        rows = await catalog_repo.list_tables(db, datasource_id, keyword, schema)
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


async def list_table_columns(table_id: int) -> list[ColumnVO]:
    async with session_scope() as db:
        rows = await catalog_repo.list_table_columns(db, table_id)
    return [
        ColumnVO(
            id=r.id,
            name=r.name,
            data_type=r.data_type,
            comment=r.comment,
            role=r.role,
            default_agg=r.default_agg,
            synonyms=r.synonyms,
            value_domain=r.value_domain,
        )
        for r in rows
    ]


async def list_datasource_columns(datasource_id: int, schema: str = "") -> list[ColumnOptionVO]:
    async with session_scope() as db:
        rows = await catalog_repo.list_datasource_columns(db, datasource_id, schema)
    return [ColumnOptionVO(name=r.name, role=r.role) for r in rows]


async def list_relations(datasource_id: int, schema: str = "") -> list[RelationVO]:
    async with session_scope() as db:
        rows = await catalog_repo.list_relations(db, datasource_id, schema)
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


async def update_table(table_id: int, comment: str, business_desc: str) -> None:
    """表语义由管理员直接维护，保存即生效：填写了注释/业务描述则置为已审核。"""
    status = "verified" if comment.strip() or business_desc.strip() else None
    async with session_scope() as db:
        if not await catalog_repo.update_table(db, table_id, comment, business_desc, status):
            raise BusinessException(ErrorCode.PARAMS_ERROR, f"表不存在: {table_id}")


async def update_column(column_id: int, role: str, default_agg: str, synonyms: list[str], value_domain: object) -> None:
    _check_role(role)
    domain = _check_domain(value_domain)
    async with session_scope() as db:
        if not await catalog_repo.update_column(db, column_id, role, default_agg, synonyms, domain):
            raise BusinessException(ErrorCode.PARAMS_ERROR, f"列不存在: {column_id}")


async def batch_update_columns(
    items: list[tuple[int, str, str, list[str], object]],
) -> int:
    """整表列标注一次事务写入；先在内存校验全部项，避免部分写入。"""
    normalized: list[tuple[int, str, str, list[str], object]] = []
    for column_id, role, default_agg, synonyms, value_domain in items:
        normalized.append((column_id, _check_role(role), default_agg, synonyms, _check_domain(value_domain)))
    async with session_scope() as db:
        for column_id, role, default_agg, synonyms, value_domain in normalized:
            if not await catalog_repo.update_column(db, column_id, role, default_agg, synonyms, value_domain):
                raise BusinessException(ErrorCode.PARAMS_ERROR, f"列不存在: {column_id}")
    return len(normalized)


async def set_relation_verified(relation_id: int, verified: bool) -> None:
    async with session_scope() as db:
        if not await catalog_repo.set_relation_verified(db, relation_id, verified):
            raise BusinessException(ErrorCode.PARAMS_ERROR, f"关系边不存在: {relation_id}")


async def batch_set_relation_verified(
    datasource_id: int, verified: bool, relation_ids: list[int] | None = None
) -> int:
    """批量核验关系边，返回命中行数（0 表示数据源无关系边）。"""
    async with session_scope() as db:
        return await catalog_repo.batch_set_relation_verified(db, datasource_id, verified, relation_ids)
