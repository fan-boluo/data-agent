"""指标卡用例：管理端读取、创建与口径更新。

业务规则在本层（名称/度量定义非空、状态合法、同数据源内重名判重），PG 事务边界在本层；
前端写操作不消费返回值，create/update 返回 None。
expression 为结构化度量 {field, aggregator, additive}，非 SQL 文本（语义层设计.md §3）。
"""

from __future__ import annotations

from typing import Any

from codegenx.ai_service.semantic.metrics import metric_repo
from codegenx.ai_service.semantic.metrics.metric_dto import MetricWriteDTO
from codegenx.ai_service.semantic.metrics.metric_vo import MetricExpressionVO, MetricVO
from db.postgres.orm_session import session_scope
from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode

# 指标卡片状态机：draft 采集初值 → verified 人工核验 → deprecated 弃用
_STATUSES: set[str] = {"draft", "verified", "deprecated"}

# 与门禁/入参对齐；service 层再兜底一次，防止绕过 Pydantic 的调用
_AGGREGATORS: set[str] = {"SUM", "COUNT", "COUNT_DISTINCT", "AVG", "MAX", "MIN"}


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
        raise BusinessException(ErrorCode.PARAMS_ERROR, "指标名不能为空")
    return stripped


def _check_expression(expr: dict[str, Any] | None) -> dict[str, Any] | None:
    """校验结构化度量：dict 非空、field 非空、aggregator 在白名单。None 表示部分更新跳过。"""
    if expr is None:
        return None
    field = str(expr.get("field") or "").strip()
    aggregator = str(expr.get("aggregator") or "").strip().upper()
    if not field:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "度量字段 field 不能为空")
    if aggregator not in _AGGREGATORS:
        raise BusinessException(ErrorCode.PARAMS_ERROR, f"不支持的聚合算子: {aggregator}")
    additive = expr.get("additive", True)
    return {"field": field, "aggregator": aggregator, "additive": bool(additive)}


async def list_metrics(datasource_id: int, schema: str = "") -> list[MetricVO]:
    async with session_scope() as db:
        rows = await metric_repo.list_metrics(db, datasource_id, schema)
    result: list[MetricVO] = []
    for r in rows:
        raw = r.expression or {}
        expr = MetricExpressionVO(
            field=str(raw.get("field", "")),
            aggregator=str(raw.get("aggregator", "SUM")),
            additive=bool(raw.get("additive", True)),
        )
        result.append(
            MetricVO(
                id=r.id,
                name=r.name,
                schema_name=r.schema_name,
                expression=expr,
                synonyms=r.synonyms,
                definition=r.definition,
                default_filters=r.default_filters,
                default_time_field=r.default_time_field,
                dimensions=r.dimensions,
                status=r.status,
            )
        )
    return result


async def create_metric(
    datasource_id: int,
    name: str,
    expression: dict[str, Any],
    synonyms: list[str],
    definition: str,
    default_filters: str,
    default_time_field: str,
    dimensions: list[str],
    status: str,
    schema_name: str = "",
) -> None:
    checked_name = _strip_required(name)
    checked_expression = _check_expression(expression)
    _check_status(status)
    if checked_name is None or checked_expression is None:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "指标名和度量定义不能为空")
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
    expression: dict[str, Any] | None = None,
    synonyms: list[str] | None = None,
    definition: str | None = None,
    default_filters: str | None = None,
    default_time_field: str | None = None,
    dimensions: list[str] | None = None,
    status: str | None = None,
) -> None:
    name = _strip_required(name)
    expression = _check_expression(expression)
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
