"""语义配置管理端 API（/admin/semantic/*，仅管理员）。

能力（对应 docs/问答设计.md 附录 A.4 / E 的初始化清单）：
  ① 数据源与模式：仓库下拉（含最后采集时间）、模式清单
  ② 表与列：浏览并人工标注 role / default_agg / value_domain / synonyms，
     表注释与业务描述由管理员直接维护，保存即生效（无需审核）
  ③ 指标卡：表达式、默认时间字段、可下钻维度维护
  ④ 关系边：查看并核验（verified）
  ⑤ 采集：按数据源触发 catalog 同步

业务规则只落在语义层元数据，不进入平台代码；本模块不含任何业务词。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from codegenx.ai_service.semantic.catalog import catalog_service
from codegenx.ai_service.semantic.catalog.catalog_request import (
    ColumnUpdateRequest,
    RelationUpdateRequest,
    TableUpdateRequest,
)
from codegenx.ai_service.semantic.catalog.catalog_vo import (
    ColumnOptionVO,
    ColumnVO,
    DatasourceVO,
    RelationVO,
    SchemaVO,
    TableVO,
)
from codegenx.ai_service.semantic.collection import crawl_service
from codegenx.ai_service.semantic.collection.crawl_request import CrawlRequest
from codegenx.ai_service.semantic.collection.crawl_vo import CrawlSummaryVO
from codegenx.ai_service.semantic.metrics import metric_service
from codegenx.ai_service.semantic.metrics.metric_request import MetricCreateRequest, MetricUpdateRequest
from codegenx.ai_service.semantic.metrics.metric_vo import MetricVO
from codegenx.gateway.middleware.auth import require_role
from codegenx.user_service.role.role_enum import UserRole
from shared.schema.common import BaseResponse
from shared.utils.result_utils import success

semantic_admin_router = APIRouter(
    prefix="/admin/semantic",
    tags=["semantic-admin"],
    dependencies=[Depends(require_role(UserRole.ADMIN))],
)


# ═══════════════════════════════════════════════════════════
# 数据源 / 模式
# ═══════════════════════════════════════════════════════════


@semantic_admin_router.get("/datasources", response_model=BaseResponse[list[DatasourceVO]])
async def list_datasources():
    """仓库下拉：id/名称/最后采集时间，管理端首屏。"""
    return success(data=await catalog_service.list_datasources())


@semantic_admin_router.get("/schemas", response_model=BaseResponse[list[SchemaVO]])
async def list_schemas(datasource_id: int = Query(alias="datasourceId")):
    """数据源下的 schema 清单（含有效表数），供表列表筛选与采集范围选择。"""
    return success(data=await catalog_service.list_schemas(datasource_id))


# ═══════════════════════════════════════════════════════════
# 表与列
# ═══════════════════════════════════════════════════════════


@semantic_admin_router.get("/tables", response_model=BaseResponse[list[TableVO]])
async def list_tables(
    datasource_id: int = Query(alias="datasourceId"),
    keyword: str = Query(default=""),
    schema: str = Query(default=""),
):
    return success(data=await catalog_service.list_tables(datasource_id, keyword, schema))


@semantic_admin_router.get("/tables/{table_id}/columns", response_model=BaseResponse[list[ColumnVO]])
async def list_table_columns(table_id: int):
    return success(data=await catalog_service.list_table_columns(table_id))


@semantic_admin_router.get("/columns", response_model=BaseResponse[list[ColumnOptionVO]])
async def list_datasource_columns(
    datasource_id: int = Query(alias="datasourceId"),
    schema: str = Query(default=""),
):
    """扁平列选项：指标表单选择默认时间字段 / 维度时使用；schema 为空表示整库。"""
    return success(data=await catalog_service.list_datasource_columns(datasource_id, schema))


@semantic_admin_router.patch("/tables/{table_id}", response_model=BaseResponse[bool])
async def update_table(table_id: int, payload: TableUpdateRequest):
    await catalog_service.update_table(table_id, payload.comment, payload.business_desc)
    return success(data=True)


@semantic_admin_router.patch("/columns/{column_id}", response_model=BaseResponse[bool])
async def update_column(column_id: int, payload: ColumnUpdateRequest):
    await catalog_service.update_column(
        column_id, payload.role, payload.default_agg, payload.synonyms, payload.value_domain
    )
    return success(data=True)


# ═══════════════════════════════════════════════════════════
# 指标卡
# ═══════════════════════════════════════════════════════════


@semantic_admin_router.get("/metrics", response_model=BaseResponse[list[MetricVO]])
async def list_metrics(
    datasource_id: int = Query(alias="datasourceId"),
    schema: str = Query(default=""),
):
    """指标卡列表；schema 为空表示该仓库全部（对应「选择模式」筛选）。"""
    return success(data=await metric_service.list_metrics(datasource_id, schema))


@semantic_admin_router.post("/metrics", response_model=BaseResponse[bool])
async def create_metric(payload: MetricCreateRequest):
    await metric_service.create_metric(
        payload.datasource_id,
        payload.name,
        payload.expression,
        payload.synonyms,
        payload.definition,
        payload.default_filters,
        payload.default_time_field,
        payload.dimensions,
        payload.status,
        payload.schema_name,
    )
    return success(data=True)


@semantic_admin_router.patch("/metrics/{metric_id}", response_model=BaseResponse[bool])
async def update_metric(metric_id: int, payload: MetricUpdateRequest):
    await metric_service.update_metric(
        metric_id,
        name=payload.name,
        schema_name=payload.schema_name,
        expression=payload.expression,
        synonyms=payload.synonyms,
        definition=payload.definition,
        default_filters=payload.default_filters,
        default_time_field=payload.default_time_field,
        dimensions=payload.dimensions,
        status=payload.status,
    )
    return success(data=True)


# ═══════════════════════════════════════════════════════════
# 关系边
# ═══════════════════════════════════════════════════════════


@semantic_admin_router.get("/relations", response_model=BaseResponse[list[RelationVO]])
async def list_relations(
    datasource_id: int = Query(alias="datasourceId"),
    schema: str = Query(default=""),
):
    """关系边列表；schema 为空表示全部，否则起点或终点落在该 schema 即命中。"""
    return success(data=await catalog_service.list_relations(datasource_id, schema))


@semantic_admin_router.patch("/relations/{relation_id}", response_model=BaseResponse[bool])
async def update_relation(relation_id: int, payload: RelationUpdateRequest):
    await catalog_service.set_relation_verified(relation_id, payload.verified)
    return success(data=True)


# ═══════════════════════════════════════════════════════════
# 采集
# ═══════════════════════════════════════════════════════════


@semantic_admin_router.post("/crawl", response_model=BaseResponse[CrawlSummaryVO])
async def crawl(payload: CrawlRequest):
    """按数据集触发采集：目录解析、只读账号与 DSN 校验在 collection 用例内完成。"""
    return success(data=await crawl_service.crawl_datasource(payload.datasource, payload.schema_name))
