"""指标卡用例：管理端读取、创建与口径更新；也是离线导入脚本的写入入口。

业务规则在本层（名称/度量定义非空、状态与来源类型合法、expression/formula 二选一、
同数据源内重名判重），PG 事务边界在本层；前端写操作不消费返回值。
expression 为结构化度量 {field, aggregator, additive}，formula 为派生指标公式树
（语义层设计.md §3），均非自由 SQL 文本。
"""

from __future__ import annotations

from datetime import date
from typing import Any

from codegenx.ai_service.semantic.metrics import metric_repo
from codegenx.ai_service.semantic.metrics.metric_dto import MetricDTO
from codegenx.ai_service.semantic.metrics.metric_vo import MetricExpressionVO, MetricVO
from codegenx.ai_service.semantic.semantic_meta import MetricCard
from db.postgres.orm_session import session_scope
from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode

# 指标卡片状态机：draft 采集初值 → verified 人工核验 → deprecated 弃用
_STATUSES: set[str] = {"draft", "verified", "deprecated"}

# 与门禁/入参对齐；service 层再兜底一次，防止绕过 Pydantic 的调用
_AGGREGATORS: set[str] = {"SUM", "COUNT", "COUNT_DISTINCT", "AVG", "MAX", "MIN"}
_SOURCE_TYPES: set[str] = {"t1", "realtime"}
_FORMULA_OPS: set[str] = {"ADD", "SUBTRACT", "MULTIPLY", "DIVIDE"}


def _check_status(status: str | None) -> str | None:
    if status is not None and status not in _STATUSES:
        raise BusinessException(ErrorCode.PARAMS_ERROR, f"非法状态: {status}")
    return status


def _check_source_type(source_type: str | None) -> str | None:
    if source_type is not None and source_type not in _SOURCE_TYPES:
        raise BusinessException(ErrorCode.PARAMS_ERROR, f"非法来源类型: {source_type}")
    return source_type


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


def _check_formula(formula: dict[str, Any] | None) -> dict[str, Any] | None:
    """派生指标公式树：只校验算子封闭集合，结构执行见 B4。"""
    if formula is None:
        return None
    if not isinstance(formula, dict) or not formula:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "formula 必须是非空公式树对象")
    op = str(formula.get("op") or "").strip().upper()
    if op not in _FORMULA_OPS:
        raise BusinessException(ErrorCode.PARAMS_ERROR, f"不支持的公式算子: {op}")
    return {**formula, "op": op}


def _check_definition(expression: dict[str, Any] | None, formula: dict[str, Any] | None) -> None:
    """基础度量与派生指标只能二选一；新建时两者皆空直接拒绝。"""
    if expression is not None and formula is not None:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "expression 与 formula 只能填一个")
    if expression is None and formula is None:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "expression 与 formula 必须填一个")


async def list_metrics(datasource_id: int, schema: str = "") -> list[MetricVO]:
    async with session_scope() as db:
        rows = await metric_repo.list_metrics(db, datasource_id, schema)
    result: list[MetricVO] = []
    for r in rows:
        raw = r.expression or {}
        expr = (
            MetricExpressionVO(
                field=str(raw.get("field", "")),
                aggregator=str(raw.get("aggregator", "SUM")),
                additive=bool(raw.get("additive", True)),
            )
            if r.expression
            else None
        )
        result.append(
            MetricVO(
                id=r.id,
                name=r.name,
                biz_name=r.biz_name or "",
                schema_name=r.schema_name or "",
                table_name=r.table_name or "",
                grain=r.grain or "",
                expression=expr,
                formula=r.formula,
                synonyms=r.synonyms or [],
                definition=r.definition or "",
                default_filters=r.default_filters or "",
                default_time_field=r.default_time_field or "",
                dimensions=r.dimensions or [],
                family_id=r.family_id or "",
                discriminator=r.discriminator or "",
                confusable_with=r.confusable_with or [],
                examples=r.examples or [],
                source_type=r.source_type or "t1",
                is_additive=bool(r.is_additive) if r.is_additive is not None else True,
                unit=r.unit or "",
                output_format=r.output_format or "",
                effective_from=r.effective_from,
                owner=r.owner or "",
                version=r.version or 1,
                status=r.status or "draft",
                semantic_binding=r.semantic_binding or "",
            )
        )
    return result


async def create_metric(
    *,
    datasource_id: int,
    name: str,
    expression: dict[str, Any] | None = None,
    formula: dict[str, Any] | None = None,
    synonyms: list[str] | None = None,
    definition: str = "",
    default_filters: str = "",
    default_time_field: str = "",
    dimensions: list[str] | None = None,
    status: str = "draft",
    schema_name: str = "",
    biz_name: str = "",
    table_name: str = "",
    grain: str = "",
    family_id: str = "",
    discriminator: str = "",
    confusable_with: list[str] | None = None,
    examples: list[str] | None = None,
    source_type: str = "t1",
    is_additive: bool = True,
    unit: str = "",
    output_format: str = "",
    effective_from: date | None = None,
    owner: str = "",
) -> int:
    """新建指标卡并返回 id（导入脚本用于回报落库结果）。"""
    checked_name = _strip_required(name)
    checked_expression = _check_expression(expression)
    checked_formula = _check_formula(formula)
    _check_definition(checked_expression, checked_formula)
    _check_status(status)
    _check_source_type(source_type)
    if checked_name is None:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "指标名不能为空")
    async with session_scope() as db:
        if await metric_repo.metric_name_exists(db, datasource_id, checked_name):
            raise BusinessException(ErrorCode.PARAMS_ERROR, f"指标「{checked_name}」已存在")
        return await metric_repo.insert_metric(
            db,
            datasource_id,
            MetricDTO(
                name=checked_name,
                biz_name=biz_name,
                schema_name=schema_name,
                table_name=table_name,
                grain=grain,
                expression=checked_expression,
                formula=checked_formula,
                synonyms=synonyms or [],
                definition=definition,
                default_filters=default_filters,
                default_time_field=default_time_field,
                dimensions=dimensions or [],
                family_id=family_id,
                discriminator=discriminator,
                confusable_with=confusable_with or [],
                examples=examples or [],
                source_type=source_type,
                is_additive=is_additive,
                unit=unit,
                output_format=output_format,
                effective_from=effective_from,
                owner=owner,
                status=status,
            ),
        )


async def update_metric(
    metric_id: int,
    *,
    name: str | None = None,
    schema_name: str | None = None,
    expression: dict[str, Any] | None = None,
    formula: dict[str, Any] | None = None,
    synonyms: list[str] | None = None,
    definition: str | None = None,
    default_filters: str | None = None,
    default_time_field: str | None = None,
    dimensions: list[str] | None = None,
    status: str | None = None,
    biz_name: str | None = None,
    table_name: str | None = None,
    grain: str | None = None,
    family_id: str | None = None,
    discriminator: str | None = None,
    confusable_with: list[str] | None = None,
    examples: list[str] | None = None,
    source_type: str | None = None,
    is_additive: bool | None = None,
    unit: str | None = None,
    output_format: str | None = None,
    effective_from: date | None = None,
    owner: str | None = None,
) -> None:
    """部分更新：未传字段保持不变；口径字段变化由 repo 自增 version 并重算绑定。"""
    name = _strip_required(name)
    expression = _check_expression(expression)
    formula = _check_formula(formula)
    if expression is not None and formula is not None:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "expression 与 formula 只能填一个")
    _check_status(status)
    _check_source_type(source_type)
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
            MetricDTO(
                name=name,
                biz_name=biz_name,
                schema_name=schema_name,
                table_name=table_name,
                grain=grain,
                expression=expression,
                formula=formula,
                synonyms=synonyms,
                definition=definition,
                default_filters=default_filters,
                default_time_field=default_time_field,
                dimensions=dimensions,
                family_id=family_id,
                discriminator=discriminator,
                confusable_with=confusable_with,
                examples=examples,
                source_type=source_type,
                is_additive=is_additive,
                unit=unit,
                output_format=output_format,
                effective_from=effective_from,
                owner=owner,
                status=status,
            ),
        )


# ═══════════════════════════════════════════════════════════
# 编译期定向读取（gates 缓存层调用，替代 snapshot 全量快照）
# ═══════════════════════════════════════════════════════════


async def match_cards(datasource_id: int, name: str) -> list[MetricCard]:
    """按指标名/synonym 精确命中（verified 优先），供门禁 G2 解析。"""
    async with session_scope() as db:
        return await metric_repo.match_by_name(db, datasource_id, name)


async def list_names(datasource_id: int, verified_only: bool = False) -> list[str]:
    """指标候选名（歧义提示）。"""
    async with session_scope() as db:
        return await metric_repo.list_names(db, datasource_id, verified_only)


async def load_cards(datasource_id: int, names: list[str] | None = None) -> list[MetricCard]:
    """定向加载指标卡（可按名字过滤）：G12 列口径 / additive 登记。"""
    async with session_scope() as db:
        return await metric_repo.load_cards(db, datasource_id, names)


async def load_bindings(datasource_id: int) -> dict[str, str]:
    """定向加载 {指标名: 口径版本绑定}：执行期语义失效校验。"""
    async with session_scope() as db:
        return await metric_repo.load_bindings(db, datasource_id)
