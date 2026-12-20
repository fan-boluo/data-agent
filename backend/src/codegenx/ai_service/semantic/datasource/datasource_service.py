"""数据源用例：数据源与模式的清单（身份来自 dataset_catalog 目录）。

数据源与 schema 的身份清单来自 db.postgres.dataset_catalog（目录驱动），
meta_datasource / meta_schema 只承载采集派生数据与 FK 锚点；
PG 事务边界在本层，repo 只做数据访问，HTTP 用例组装 VO。
"""

from __future__ import annotations

from codegenx.ai_service.semantic.datasource import datasource_repo
from codegenx.ai_service.semantic.datasource.datasource_vo import DatasourceVO, SchemaVO
from db.postgres import dataset_catalog
from db.postgres.orm_session import session_scope


async def list_datasources() -> list[DatasourceVO]:
    """仓库清单：身份来自数据集目录（按库去重），列表时幂等登记 meta_datasource 行。

    未采集的数据源也出现在管理端（可触发首次采集），DB 只反查最近采集时间；
    行 id 作为前端后续接口的 datasourceId 与采集派生数据的 FK 锚点。
    """
    db_names = sorted({d.db for d in dataset_catalog.PUBLIC_DATASETS})
    async with session_scope() as db:
        ids = {name: await datasource_repo.ensure_datasource(db, name) for name in db_names}
        last_crawl = await datasource_repo.last_crawl_by_datasource(db)
    return [DatasourceVO(id=ids[name], name=name, last_crawl_at=last_crawl.get(name)) for name in db_names]


async def list_schemas(datasource_id: int) -> list[SchemaVO]:
    """schema 清单：身份来自数据集目录（未采集的显示 0 表），DB 只反查已采集表数。"""
    async with session_scope() as db:
        entity = await datasource_repo.get_datasource(db, datasource_id)
        if entity is None:
            return []
        crawled = await datasource_repo.table_total_by_schema(db, entity.name)
    return [
        SchemaVO(name=dataset.schema, table_total=crawled.get(dataset.schema, 0))
        for dataset in dataset_catalog.PUBLIC_DATASETS
        if dataset.db == entity.name
    ]
