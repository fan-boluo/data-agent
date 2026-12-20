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


# ═══════════════════════════════════════════════════════════
# 运行期只读：检索/门禁链路的数据源解析（原 retrieval_repo，真源统一到本模块）
# ═══════════════════════════════════════════════════════════


async def list_enabled_datasources() -> list[dict]:
    """仅返回已启用的数据源（id/name；与 resolve_datasource 的 enabled 过滤口径一致，避免误提示）。"""
    async with session_scope() as db:
        rows = await datasource_repo.list_enabled(db)
    return [{"id": int(r.id), "name": str(r.name)} for r in rows]


async def resolve_datasource(name: str | None) -> tuple[int, str]:
    """按名称解析已启用数据源 → (id, name)；name 为空时要求全局唯一。

    失败抛 LookupError（工具/门禁层转成可读提示），不做静默兜底。
    """
    if name:
        async with session_scope() as db:
            row = await datasource_repo.get_enabled_by_name(db, name)
        if row is None:
            known = ", ".join(d["name"] for d in await list_enabled_datasources()) or "无"
            raise LookupError(f"未知数据源 '{name}'（已注册：{known}）")
        return int(row.id), str(row.name)

    async with session_scope() as db:
        rows = await datasource_repo.list_enabled(db, limit=2)
    if not rows:
        raise LookupError("语义层暂无已注册数据源，请先执行 catalog 采集")
    if len(rows) > 1:
        known = ", ".join(str(r.name) for r in rows)
        raise LookupError(f"存在多个数据源（{known}），请显式指定 datasource")
    return int(rows[0].id), str(rows[0].name)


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
