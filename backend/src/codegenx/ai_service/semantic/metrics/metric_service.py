"""指标卡用例：管理端读取、创建与口径更新。

业务规则在本层（名称/表达式非空、状态合法、同数据源内重名判重），PG 事务边界在本层；
前端写操作不消费返回值，create/update 返回 None。
"""

from __future__ import annotations

from codegenx.ai_service.semantic.metrics import metric_repo
from codegenx.ai_service.semantic.metrics.metric_dto import MetricWriteDTO
from codegenx.ai_service.semantic.metrics.metric_vo import MetricVO
from db.postgres.orm_session import session_scope
from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode

# 指标卡片状态机：draft 采集初值 → verified 人工核验 → deprecated 弃用
_STATUSES: set[str] = {"draft", "verified", "deprecated"}


def _check_status(status: str) -> str:
    if status not in _STATUSES:
        raise BusinessException(ErrorCode.PARAMS_ERROR, f"非法状态: {status}")
    return status


def _strip_required(value: str | None) -> str | None:
    """None 原样返回（部分更新语义）；传入空串报错。"""
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "指标名和表达式不能为空")
    return stripped


async def list_metrics(datasource_id: int, schema: str = "") -> list[MetricVO]:
    async with session_scope() as db:
        rows = await metric_repo.list_metrics(db, datasource_id, schema)
    return [
        MetricVO(
            id=r.id,
            name=r.name,
            schema_name=r.schema_name,
            expression=r.expression,
            synonyms=r.synonyms,
            definition=r.definition,
            default_filters=r.default_filters,
            default_time_field=r.default_time_field,
            dimensions=r.dimensions,
            status=r.status,
        )
        for r in rows
    ]


async def create_metric(
    datasource_id: int,
    name: str,
    expression: str,
    synonyms: list[str],
    definition: str,
    default_filters: str,
    default_time_field: str,
    dimensions: list[str],
    status: str,
    schema_name: str = "",
) -> None:
    # 新建入参为 str（非 None），校验去空白后断言窄化回 str
    checked_name = _strip_required(name)
    checked_expression = _strip_required(expression)
    _check_status(status)
    assert checked_name is not None and checked_expression is not None
    async with session_scope() as db:
        if await metric_repo.metric_name_exists(db, datasource_id, checked_name):
            raise BusinessException(ErrorCode.PARAMS_ERROR, f"指标「{checked_name}」已存在")
        await metric_repo.insert_metric(
            db,
            datasource_id,
            MetricWriteDTO(
                name=checked_name,
                schema_name=schema_name,
                expression=checked_expression,
                synonyms=synonyms,
                definition=definition,
                default_filters=default_filters,
                default_time_field=default_time_field,
                dimensions=dimensions,
                status=status,
            ),
        )


async def update_metric(
    metric_id: int,
    name: str | None = None,
    schema_name: str | None = None,
    expression: str | None = None,
    synonyms: list[str] | None = None,
    definition: str | None = None,
    default_filters: str | None = None,
    default_time_field: str | None = None,
    dimensions: list[str] | None = None,
    status: str | None = None,
) -> None:
    name = _strip_required(name)
    expression = _strip_required(expression)
    if status is not None:
        _check_status(status)
    async with session_scope() as db:
        entity = await metric_repo.get_metric(db, metric_id)
        if entity is None:
            raise BusinessException(ErrorCode.PARAMS_ERROR, f"指标不存在: {metric_id}")
        if (
            name is not None
            and name != entity.name
            and await metric_repo.metric_name_exists(db, entity.datasource_id, name, exclude_id=metric_id)
        ):
            raise BusinessException(ErrorCode.PARAMS_ERROR, f"指标「{name}」已存在")
        await metric_repo.update_metric(
            db,
            metric_id,
            MetricWriteDTO(
                name=name,
                schema_name=schema_name,
                expression=expression,
                synonyms=synonyms,
                definition=definition,
                default_filters=default_filters,
                default_time_field=default_time_field,
                dimensions=dimensions,
                status=status,
            ),
        )
