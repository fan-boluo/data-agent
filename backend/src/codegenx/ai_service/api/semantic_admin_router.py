"""语义配置管理端 API（/admin/semantic/*，仅管理员）。

能力（对应 docs/问答设计.md 附录 A.4 / E 的初始化清单）：
  ① 数据源概览：表/列/指标/关系计数 + 就绪等级 + 缺口清单
  ② 表与列：浏览并人工标注 role / default_agg / value_domain / synonyms；
     表注释与业务描述由管理员直接维护，保存即生效（无需审核）
  ③ 指标卡：表达式、默认时间字段、可下钻维度维护
  ④ 关系边：查看并核验（verified）
  ⑤ 采集：按数据源触发 catalog 同步

业务规则只落在语义层元数据，不进入平台代码；本模块不含任何业务词。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from codegenx.ai_service.semantic.store import admin_store
from codegenx.gateway.middleware.auth import require_role
from codegenx.user_service.user_enums import UserRole
from db.postgres.business_client import get_biz_dsn
from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode
from shared.utils.result_utils import success

semantic_admin_router = APIRouter(
    prefix="/admin/semantic",
    tags=["semantic-admin"],
    dependencies=[Depends(require_role(UserRole.ADMIN))],
)


# ═══════════════════════════════════════════════════════════
# 请求体
# ═══════════════════════════════════════════════════════════


class TableUpdateRequest(BaseModel):
    """表级字段：注释/业务描述由管理员维护，保存即生效；status 保留兼容。"""

    comment: str | None = None
    business_desc: str | None = Field(default=None, alias="businessDesc")
    status: str | None = None


class ColumnUpdateRequest(BaseModel):
    """列级标注：role 是门禁依据，value_domain 支持列表或映射。"""

    role: str | None = None
    default_agg: str | None = Field(default=None, alias="defaultAgg")
    synonyms: list[str] | None = None
    value_domain: Any = Field(default=None, alias="valueDomain")
    business_desc: str | None = Field(default=None, alias="businessDesc")


class MetricCreateRequest(BaseModel):
    datasource_id: int = Field(alias="datasourceId")
    name: str
    expression: str
    synonyms: list[str] = Field(default_factory=list)
    definition: str = ""
    default_filters: str = Field(default="", alias="defaultFilters")
    default_time_field: str = Field(default="", alias="defaultTimeField")
    grain: str = ""
    dimensions: list[str] = Field(default_factory=list)
    status: str = "draft"
    schema_name: str = Field(default="", alias="schemaName")


class MetricUpdateRequest(BaseModel):
    """指标卡部分更新：只有传入的字段会被写入。"""

    name: str | None = None
    expression: str | None = None
    synonyms: list[str] | None = None
    definition: str | None = None
    default_filters: str | None = Field(default=None, alias="defaultFilters")
    default_time_field: str | None = Field(default=None, alias="defaultTimeField")
    grain: str | None = None
    dimensions: list[str] | None = None
    status: str | None = None
    schema_name: str | None = Field(default=None, alias="schemaName")


class RelationUpdateRequest(BaseModel):
    verified: bool


class CrawlRequest(BaseModel):
    datasource_id: int = Field(alias="datasourceId")
    embed: bool = False
    schema_name: str = Field(default="", alias="schema")


# ═══════════════════════════════════════════════════════════
# 参数校验
# ═══════════════════════════════════════════════════════════


def _check_status(status: str) -> str:
    if status not in admin_store.STATUSES:
        raise BusinessException(ErrorCode.PARAMS_ERROR, f"非法状态: {status}")
    return status


def _check_role(role: str) -> str:
    if role not in admin_store.COLUMN_ROLES:
        raise BusinessException(ErrorCode.PARAMS_ERROR, f"非法列角色: {role}")
    return role


def _check_domain(value: Any) -> Any:
    """值域只接受列表（枚举）或映射（标准值→同义词）。"""
    if value is not None and not isinstance(value, (list, dict)):
        raise BusinessException(ErrorCode.PARAMS_ERROR, "valueDomain 必须是数组或对象")
    return value


def _has_annotation(fields: dict) -> bool:
    """是否填写了语义信息（非空注释或业务描述）。"""
    return any(str(fields.get(key) or "").strip() for key in ("comment", "business_desc"))


# ═══════════════════════════════════════════════════════════
# 数据源 / 就绪
# ═══════════════════════════════════════════════════════════


@semantic_admin_router.get("/datasources")
async def list_datasources():
    """数据源概览：计数与就绪等级，管理端首屏。"""
    return success(data=await admin_store.list_datasource_overview())


# ═══════════════════════════════════════════════════════════
# 表与列
# ═══════════════════════════════════════════════════════════


@semantic_admin_router.get("/tables")
async def list_tables(
    datasource_id: int = Query(alias="datasourceId"),
    keyword: str = Query(default=""),
    schema: str = Query(default=""),
    status: str = Query(default=""),
):
    return success(data=await admin_store.list_tables(datasource_id, keyword, schema, status))


@semantic_admin_router.get("/schemas")
async def list_schemas(datasource_id: int = Query(alias="datasourceId")):
    """数据源下的 schema 清单，供表列表筛选。"""
    return success(data=await admin_store.list_schemas(datasource_id))


@semantic_admin_router.get("/tables/{table_id}/columns")
async def list_table_columns(table_id: int):
    return success(data=await admin_store.list_table_columns(table_id))


@semantic_admin_router.get("/columns")
async def list_datasource_columns(datasource_id: int = Query(alias="datasourceId")):
    """扁平列清单：指标表单选择默认时间字段 / 维度时使用。"""
    return success(data=await admin_store.list_datasource_columns(datasource_id))


@semantic_admin_router.patch("/tables/{table_id}")
async def update_table(table_id: int, payload: TableUpdateRequest):
    fields = payload.model_dump(exclude_unset=True)
    if "status" in fields:
        _check_status(fields["status"])
    elif _has_annotation(fields):
        # 表语义仅管理员维护，保存注释/业务描述即生效，不需要二次审核
        fields["status"] = "verified"
    try:
        await admin_store.update_table(table_id, fields)
    except LookupError as exc:
        raise BusinessException(ErrorCode.PARAMS_ERROR, str(exc)) from exc
    return success(data=True)


@semantic_admin_router.patch("/columns/{column_id}")
async def update_column(column_id: int, payload: ColumnUpdateRequest):
    fields = payload.model_dump(exclude_unset=True)
    if "role" in fields:
        _check_role(fields["role"])
    if "value_domain" in fields:
        fields["value_domain"] = _check_domain(fields["value_domain"])
    try:
        return success(data=await admin_store.update_column(column_id, fields))
    except LookupError as exc:
        raise BusinessException(ErrorCode.PARAMS_ERROR, str(exc)) from exc


# ═══════════════════════════════════════════════════════════
# 指标卡
# ═══════════════════════════════════════════════════════════


@semantic_admin_router.get("/metrics")
async def list_metrics(
    datasource_id: int = Query(alias="datasourceId"),
    schema: str = Query(default=""),
):
    """指标卡列表；schema 为空表示全部（对应「选择模式」筛选）。"""
    return success(data=await admin_store.list_metrics(datasource_id, schema))


@semantic_admin_router.post("/metrics")
async def create_metric(payload: MetricCreateRequest):
    fields = payload.model_dump(by_alias=False)
    fields["name"] = fields["name"].strip()
    fields["expression"] = fields["expression"].strip()
    if not fields["name"]:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "指标名不能为空")
    if not fields["expression"]:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "指标表达式不能为空")
    _check_status(fields["status"])
    try:
        return success(data=await admin_store.create_metric(payload.datasource_id, fields))
    except LookupError as exc:
        raise BusinessException(ErrorCode.PARAMS_ERROR, str(exc)) from exc


@semantic_admin_router.patch("/metrics/{metric_id}")
async def update_metric(metric_id: int, payload: MetricUpdateRequest):
    fields = payload.model_dump(exclude_unset=True)
    for key in ("name", "expression"):
        if key in fields:
            fields[key] = (fields[key] or "").strip()
            if not fields[key]:
                raise BusinessException(ErrorCode.PARAMS_ERROR, f"{key} 不能为空")
    if "status" in fields:
        _check_status(fields["status"])
    try:
        return success(data=await admin_store.update_metric(metric_id, fields))
    except LookupError as exc:
        raise BusinessException(ErrorCode.PARAMS_ERROR, str(exc)) from exc


# ═══════════════════════════════════════════════════════════
# 关系边
# ═══════════════════════════════════════════════════════════


@semantic_admin_router.get("/relations")
async def list_relations(
    datasource_id: int = Query(alias="datasourceId"),
    schema: str = Query(default=""),
):
    """关系边列表；schema 为空表示全部（对应「选择模式」筛选）。"""
    return success(data=await admin_store.list_relations(datasource_id, schema))


@semantic_admin_router.patch("/relations/{relation_id}")
async def update_relation(relation_id: int, payload: RelationUpdateRequest):
    try:
        await admin_store.set_relation_verified(relation_id, payload.verified)
    except LookupError as exc:
        raise BusinessException(ErrorCode.PARAMS_ERROR, str(exc)) from exc
    return success(data=True)


# ═══════════════════════════════════════════════════════════
# 采集
# ═══════════════════════════════════════════════════════════


@semantic_admin_router.post("/crawl")
async def crawl(payload: CrawlRequest):
    """按数据源触发采集：连接信息统一取 PUBLIC_DATASETS（口令密文由 DB_SECRET_KEY 解密）。"""
    ds = await admin_store.get_datasource(payload.datasource_id)
    if not ds:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "数据源不存在")

    schema_name = payload.schema_name.strip()
    # 按 db.schema 取该数据集专属只读账号（同库多 schema 不串账号）；未指定 schema 时按库首条兜底
    dsn = get_biz_dsn(str(ds["name"]), schema_name)
    if not dsn:
        raise BusinessException(
            ErrorCode.PARAMS_ERROR,
            f"数据源 {ds['name']}.{schema_name or '*'} 未在 PUBLIC_DATASETS 中配置连接信息",
        )

    from codegenx.ai_service.semantic.catalog.pg_crawler import crawl as run_crawl

    summary = await run_crawl(
        str(ds["name"]),
        dsn,
        description=str(ds["description"] or ""),
        embed=payload.embed,
        schemas=[schema_name] if schema_name else None,
    )
    return success(data=summary)
