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

from fastapi import APIRouter, Depends, Query, Request

from codegenx.ai_service.semantic.collection import crawl_service
from codegenx.ai_service.semantic.collection.crawl_request import CrawlRequest
from codegenx.ai_service.semantic.collection.crawl_vo import CrawlSummaryVO
from codegenx.ai_service.semantic.column import column_service
from codegenx.ai_service.semantic.column.column_request import (
    ColumnBatchUpdateRequest,
    ColumnUpdateRequest,
)
from codegenx.ai_service.semantic.column.column_vo import ColumnOptionVO, ColumnVO
from codegenx.ai_service.semantic.datasource import datasource_service
from codegenx.ai_service.semantic.datasource.datasource_vo import DatasourceVO, SchemaVO
from codegenx.ai_service.semantic.metrics import metric_service
from codegenx.ai_service.semantic.metrics.metric_request import MetricCreateRequest, MetricUpdateRequest
from codegenx.ai_service.semantic.metrics.metric_vo import MetricVO
from codegenx.ai_service.semantic.policy import biz_role_service, policy_service
from codegenx.ai_service.semantic.policy.policy_enum import SubjectType
from codegenx.ai_service.semantic.policy.policy_request import (
    BizRoleMembersRequest,
    BizRoleUpsertRequest,
    ColumnPolicyUpsertRequest,
    RoleScopeUpsertRequest,
    RowPolicyUpsertRequest,
)
from codegenx.ai_service.semantic.policy.policy_vo import (
    BizRoleVO,
    ColumnPolicyVO,
    RoleScopeVO,
    RowPolicyVO,
)
from codegenx.ai_service.semantic.readiness import readiness_service
from codegenx.ai_service.semantic.readiness.readiness_vo import DatasourceReadinessVO
from codegenx.ai_service.semantic.relation import relation_service
from codegenx.ai_service.semantic.relation.relation_request import (
    RelationBatchUpdateRequest,
    RelationUpdateRequest,
)
from codegenx.ai_service.semantic.relation.relation_vo import RelationVO
from codegenx.ai_service.semantic.table import table_service
from codegenx.ai_service.semantic.table.table_request import TableUpdateRequest
from codegenx.ai_service.semantic.table.table_vo import TableVO
from codegenx.gateway.middleware.auth import get_login_user, require_role
from codegenx.gateway.middleware.jwt_auth import JWTUser
from codegenx.user_service.role import repository as role_repo
from codegenx.user_service.role.role_enum import UserRole
from db.postgres.orm_session import session_scope
from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode
from shared.schema.common import BaseResponse
from shared.utils.result_utils import success

semantic_admin_router = APIRouter(
    prefix="/admin/semantic",
    tags=["semantic-admin"],
    dependencies=[Depends(require_role(UserRole.ADMIN))],
)


async def require_policy_manager(request: Request) -> JWTUser:
    """权限配置守卫：admin 或 biz_db_admin（实时查 DB，不信 JWT 快照）。

    业务角色、数据范围、行列策略归业务库管理员维护，与指标卡/表/关系等高权限
    语义配置解耦；角色持有实时查 platform.user_role，授权变更后立即生效。
    """
    login_user = await get_login_user(request)
    async with session_scope() as db:
        for code in (UserRole.ADMIN, UserRole.BIZ_DB_ADMIN):
            if await role_repo.has_active_role_by_code(db, login_user.user_id, code):
                return login_user
    raise BusinessException(ErrorCode.NO_AUTH_ERROR, "仅管理员或业务库管理员可维护权限配置")


semantic_policy_router = APIRouter(
    prefix="/admin/semantic",
    tags=["semantic-policy"],
    dependencies=[Depends(require_policy_manager)],
)


# ═══════════════════════════════════════════════════════════
# 数据源 / 模式
# ═══════════════════════════════════════════════════════════


@semantic_policy_router.get("/datasources", response_model=BaseResponse[list[DatasourceVO]])
async def list_datasources():
    """仓库下拉：id/名称/最后采集时间。

    admin 与 biz_db_admin 均可读；业务角色「所属业务库」下拉依赖此接口。
    """
    return success(data=await datasource_service.list_datasources())


@semantic_admin_router.get("/schemas", response_model=BaseResponse[list[SchemaVO]])
async def list_schemas(datasource_id: int = Query(alias="datasourceId")):
    """数据源下的 schema 清单（含有效表数），供表列表筛选与采集范围选择。"""
    return success(data=await datasource_service.list_schemas(datasource_id))


# ═══════════════════════════════════════════════════════════
# 表与列
# ═══════════════════════════════════════════════════════════


@semantic_admin_router.get("/tables", response_model=BaseResponse[list[TableVO]])
async def list_tables(
    datasource_id: int = Query(alias="datasourceId"),
    keyword: str = Query(default=""),
    schema: str = Query(default=""),
):
    return success(data=await table_service.list_tables(datasource_id, keyword, schema))


@semantic_admin_router.get("/tables/{table_id}/columns", response_model=BaseResponse[list[ColumnVO]])
async def list_table_columns(table_id: int):
    return success(data=await column_service.list_table_columns(table_id))


@semantic_admin_router.get("/columns", response_model=BaseResponse[list[ColumnOptionVO]])
async def list_datasource_columns(
    datasource_id: int = Query(alias="datasourceId"),
    schema: str = Query(default=""),
):
    """扁平列选项：指标表单选择默认时间字段 / 维度时使用；schema 为空表示整库。"""
    return success(data=await column_service.list_datasource_columns(datasource_id, schema))


@semantic_admin_router.patch("/tables/{table_id}", response_model=BaseResponse[bool])
async def update_table(table_id: int, payload: TableUpdateRequest):
    await table_service.update_table(table_id, payload.comment, payload.business_desc)
    return success(data=True)


@semantic_admin_router.patch("/columns/batch", response_model=BaseResponse[int])
async def batch_update_columns(payload: ColumnBatchUpdateRequest):
    """整表列标注统一保存，返回本次写入列数。"""
    count = await column_service.batch_update_columns(
        [(c.id, c.role, c.default_agg, c.synonyms, c.value_domain) for c in payload.columns]
    )
    return success(data=count)


@semantic_admin_router.patch("/columns/{column_id}", response_model=BaseResponse[bool])
async def update_column(column_id: int, payload: ColumnUpdateRequest):
    await column_service.update_column(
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
        datasource_id=payload.datasource_id,
        name=payload.name,
        biz_name=payload.biz_name,
        schema_name=payload.schema_name,
        table_name=payload.table_name,
        grain=payload.grain,
        expression=payload.expression.model_dump() if payload.expression is not None else None,
        formula=payload.formula,
        synonyms=payload.synonyms,
        definition=payload.definition,
        default_filters=payload.default_filters,
        default_time_field=payload.default_time_field,
        dimensions=payload.dimensions,
        family_id=payload.family_id,
        discriminator=payload.discriminator,
        confusable_with=payload.confusable_with,
        examples=payload.examples,
        source_type=payload.source_type,
        is_additive=payload.is_additive,
        unit=payload.unit,
        output_format=payload.output_format,
        effective_from=payload.effective_from,
        owner=payload.owner,
        status=payload.status,
    )
    return success(data=True)


@semantic_admin_router.patch("/metrics/{metric_id}", response_model=BaseResponse[bool])
async def update_metric(metric_id: int, payload: MetricUpdateRequest):
    await metric_service.update_metric(
        metric_id,
        name=payload.name,
        biz_name=payload.biz_name,
        schema_name=payload.schema_name,
        table_name=payload.table_name,
        grain=payload.grain,
        expression=payload.expression.model_dump() if payload.expression is not None else None,
        formula=payload.formula,
        synonyms=payload.synonyms,
        definition=payload.definition,
        default_filters=payload.default_filters,
        default_time_field=payload.default_time_field,
        dimensions=payload.dimensions,
        family_id=payload.family_id,
        discriminator=payload.discriminator,
        confusable_with=payload.confusable_with,
        examples=payload.examples,
        source_type=payload.source_type,
        is_additive=payload.is_additive,
        unit=payload.unit,
        output_format=payload.output_format,
        effective_from=payload.effective_from,
        owner=payload.owner,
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
    return success(data=await relation_service.list_relations(datasource_id, schema))


@semantic_admin_router.patch("/relations/{relation_id}", response_model=BaseResponse[bool])
async def update_relation(relation_id: int, payload: RelationUpdateRequest):
    await relation_service.set_relation_verified(relation_id, payload.verified)
    return success(data=True)


@semantic_admin_router.patch("/relations/batch/verified", response_model=BaseResponse[int])
async def batch_update_relations(payload: RelationBatchUpdateRequest):
    """批量核验：relationIds 为空则整库按 verified 值翻转，返回命中行数。"""
    count = await relation_service.batch_set_relation_verified(
        payload.datasource_id, payload.verified, payload.relation_ids
    )
    return success(data=count)


# ═══════════════════════════════════════════════════════════
# 采集
# ═══════════════════════════════════════════════════════════


@semantic_admin_router.post("/crawl", response_model=BaseResponse[CrawlSummaryVO])
async def crawl(payload: CrawlRequest):
    """按数据集触发采集：目录解析、只读账号与 DSN 校验在 collection 用例内完成。"""
    return success(data=await crawl_service.crawl_datasource(payload.datasource, payload.schema_name))


# ═══════════════════════════════════════════════════════════
# 就绪判定（L0/L1/L2）
# ═══════════════════════════════════════════════════════════


@semantic_admin_router.get("/readiness", response_model=BaseResponse[DatasourceReadinessVO])
async def readiness(
    datasource_id: int = Query(alias="datasourceId"),
    schema: str = Query(default=""),
):
    """按 schema 评估就绪状态；schema 为空时评估该数据源全部模式。"""
    return success(data=await readiness_service.evaluate_datasource(datasource_id, schema))


# ═══════════════════════════════════════════════════════════
# 权限配置：角色数据范围 + 行权限策略
# ═══════════════════════════════════════════════════════════


@semantic_policy_router.get("/biz-roles", response_model=BaseResponse[list[BizRoleVO]])
async def list_biz_roles(
    datasource_id: int = Query(default=0, alias="datasourceId"),
    keyword: str = Query(default=""),
    schema_name: str = Query(default="", alias="schema"),
):
    """业务角色列表；datasourceId 为 0 表示全部数据源，schema 为空表示不限模式。"""
    return success(data=await biz_role_service.list_biz_roles(datasource_id, keyword, schema_name))


@semantic_policy_router.post("/biz-roles", response_model=BaseResponse[bool])
async def upsert_biz_role(payload: BizRoleUpsertRequest):
    await biz_role_service.upsert_biz_role(
        payload.datasource_id,
        payload.role_code,
        payload.role_name,
        payload.description,
        payload.enabled,
        payload.schema_name,
    )
    return success(data=True)


@semantic_policy_router.get("/biz-roles/{biz_role_id}/members", response_model=BaseResponse[list[str]])
async def get_biz_role_members(biz_role_id: int):
    """业务角色当前成员 user_id 列表，供「设置用户」弹窗回填。"""
    return success(data=await biz_role_service.list_biz_role_members(biz_role_id))


@semantic_policy_router.put("/biz-roles/{biz_role_id}/members", response_model=BaseResponse[bool])
async def set_biz_role_members(biz_role_id: int, payload: BizRoleMembersRequest):
    await biz_role_service.set_biz_role_members(biz_role_id, payload.user_ids)
    return success(data=True)


@semantic_policy_router.delete("/biz-roles/{biz_role_id}", response_model=BaseResponse[bool])
async def delete_biz_role(biz_role_id: int):
    await biz_role_service.delete_biz_role(biz_role_id)
    return success(data=True)


@semantic_policy_router.get("/role-scopes", response_model=BaseResponse[list[RoleScopeVO]])
async def list_role_scopes(
    subject_type: str = Query(default="", alias="subjectType"),
    keyword: str = Query(default=""),
    datasource_id: int = Query(default=0, alias="datasourceId"),
    schema: str = Query(default=""),
):
    """角色/用户数据范围列表；按仓库/模式过滤时 user/all 通用范围保留。"""
    return success(data=await policy_service.list_role_scopes(subject_type, keyword, datasource_id, schema))


@semantic_policy_router.post("/role-scopes", response_model=BaseResponse[bool])
async def upsert_role_scope(payload: RoleScopeUpsertRequest):
    await policy_service.upsert_role_scope(
        payload.subject_type,
        payload.subject_id,
        payload.scope_dim,
        payload.scope_type,
        payload.scope_values,
        payload.enabled,
        payload.datasource_id,
    )
    return success(data=True)


@semantic_policy_router.delete("/role-scopes", response_model=BaseResponse[bool])
async def delete_role_scope(
    subject_type: SubjectType = Query(default=SubjectType.ROLE, alias="subjectType"),
    subject_id: str = Query(default="", alias="subjectId"),
    scope_dim: str = Query(alias="scopeDim"),
):
    await policy_service.delete_role_scope(str(subject_type), subject_id, scope_dim)
    return success(data=True)


@semantic_policy_router.get("/row-policies", response_model=BaseResponse[list[RowPolicyVO]])
async def list_row_policies(
    datasource_id: int = Query(default=0, alias="datasourceId"),
    schema: str = Query(default=""),
):
    """行权限策略列表；datasourceId 为 0 表示全部数据源。"""
    return success(data=await policy_service.list_row_policies(datasource_id, schema))


@semantic_policy_router.post("/row-policies", response_model=BaseResponse[bool])
async def upsert_row_policy(payload: RowPolicyUpsertRequest):
    await policy_service.upsert_row_policy(
        payload.datasource_id,
        payload.schema_name,
        payload.table_name,
        payload.scope_dim,
        payload.scope_field,
        payload.scope_type,
        payload.required,
        payload.enabled,
    )
    return success(data=True)


@semantic_policy_router.delete("/row-policies", response_model=BaseResponse[bool])
async def delete_row_policy(
    datasource_id: int = Query(alias="datasourceId"),
    schema_name: str = Query(default="", alias="schemaName"),
    table_name: str = Query(alias="tableName"),
    scope_dim: str = Query(alias="scopeDim"),
):
    await policy_service.delete_row_policy(datasource_id, schema_name, table_name, scope_dim)
    return success(data=True)


@semantic_policy_router.get("/column-policies", response_model=BaseResponse[list[ColumnPolicyVO]])
async def list_column_policies(
    datasource_id: int = Query(default=0, alias="datasourceId"),
    schema: str = Query(default=""),
):
    """列权限策略列表；datasourceId 为 0 表示全部数据源。"""
    return success(data=await policy_service.list_column_policies(datasource_id, schema))


@semantic_policy_router.post("/column-policies", response_model=BaseResponse[bool])
async def upsert_column_policy(payload: ColumnPolicyUpsertRequest):
    await policy_service.upsert_column_policy(
        payload.datasource_id,
        payload.schema_name,
        payload.table_name,
        payload.column_name,
        payload.policy_type,
        payload.mask_rule,
        payload.subject_type,
        payload.subject_id,
        payload.enabled,
    )
    return success(data=True)


@semantic_policy_router.delete("/column-policies", response_model=BaseResponse[bool])
async def delete_column_policy(
    datasource_id: int = Query(alias="datasourceId"),
    schema_name: str = Query(default="", alias="schemaName"),
    table_name: str = Query(alias="tableName"),
    column_name: str = Query(alias="columnName"),
    subject_type: SubjectType = Query(default=SubjectType.ROLE, alias="subjectType"),
    subject_id: str = Query(default="", alias="subjectId"),
):
    await policy_service.delete_column_policy(
        datasource_id, schema_name, table_name, column_name, str(subject_type), subject_id
    )
    return success(data=True)
