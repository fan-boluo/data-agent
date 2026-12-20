"""数据集就绪判定：按问数设计.md §3 的 L0/L1/L2 标准逐 schema 评估。

等级口径（每轮重算，不落库、不锁会话）：
  L0 元数据未就绪 —— 表卡未采集或无 verified 表；
  L1 可明细      —— ≥1 verified 表 且 存在已标注 role 的列（列可解析）；
  L2 可聚合/分组  —— L1 且 ≥1 verified 指标（含默认时间字段 + 维度登记）且 存在 verified 关系边。

判定规则为纯函数（evaluate_schema），repo 只取数，便于离线报告与单测复用。
L3/L4 属 B 阶段（模板登记、数学验证器），本判定最高到 L2。
"""

from __future__ import annotations

from codegenx.ai_service.semantic.readiness import readiness_repo
from codegenx.ai_service.semantic.readiness.readiness_vo import (
    DatasourceReadinessVO,
    ReadinessCheckVO,
    SchemaReadinessVO,
)
from db.postgres.orm_session import session_scope

_LEVEL_ORDER = {"L0": 0, "L1": 1, "L2": 2}


def evaluate_schema(
    schema_name: str,
    *,
    table_total: int,
    table_verified: int,
    column_total: int,
    column_annotated: int,
    metric: dict[str, object] | None,
    relation_verified: bool,
    freshness_tables: int = 0,
) -> SchemaReadinessVO:
    """纯函数：按统计与样例指标判定单个 schema 的等级与缺口。"""
    checks: list[ReadinessCheckVO] = []
    gaps: list[str] = []

    # L1 前置：verified 表 + 已标注列
    has_verified_table = table_verified > 0
    checks.append(
        ReadinessCheckVO(
            name="表已核验",
            passed=has_verified_table,
            detail=f"verified 表 {table_verified}/{table_total}（表填业务描述即 verified）",
        )
    )
    if not has_verified_table:
        gaps.append("补全表业务描述并核验（至少 1 张 verified 表）")

    has_annotated_column = column_annotated > 0
    checks.append(
        ReadinessCheckVO(
            name="列可解析",
            passed=has_annotated_column,
            detail=f"已标注 role 的列 {column_annotated} 列（dimension/measure/time/key）",
        )
    )
    if not has_annotated_column:
        gaps.append("为度量/时间/维度列标注 role（至少 1 列非 unknown）")

    l1 = has_verified_table and has_annotated_column

    # 新鲜度列约定（软检查）：每张表应登记约定批次列（update_time/etl_date 等），
    # 作为 G4 新鲜度探测依据；只提示缺口，不参与 L1/L2 等级判定。
    has_freshness = freshness_tables >= table_total
    checks.append(
        ReadinessCheckVO(
            name="新鲜度列约定",
            passed=has_freshness,
            detail=f"登记约定批次列（update_time/etl_date 等）的表 {freshness_tables}/{table_total}",
        )
    )
    if not has_freshness:
        gaps.append("为缺少批次列的表登记 update_time/etl_date（G4 新鲜度探测依据，不参与等级判定）")

    # L2 前置：verified 指标 + 默认时间字段 + 维度登记 + verified 关系边
    metric_count = int(metric.get("count", 1)) if metric else 0
    has_metric = metric_count > 0
    checks.append(
        ReadinessCheckVO(
            name="已核验指标",
            passed=has_metric,
            detail=(f"已核验指标 {metric_count} 个" if has_metric else "无已核验指标（草稿审核后计入）"),
        )
    )
    if not has_metric:
        gaps.append("至少审核通过 1 个指标卡")

    has_time = bool(metric and metric.get("has_time"))
    checks.append(
        ReadinessCheckVO(
            name="默认时间字段",
            passed=has_time,
            detail=("已配置默认时间字段" if has_time else "已核验指标未配置默认时间字段"),
        )
    )
    if has_metric and not has_time:
        gaps.append("为 verified 指标配置默认时间字段")

    dimensions = list(metric.get("dimensions") or []) if metric else []
    has_dim = bool(dimensions)
    checks.append(
        ReadinessCheckVO(
            name="维度登记",
            passed=has_dim,
            detail=(f"已登记维度 {len(dimensions)} 个" if has_dim else "已核验指标未登记维度"),
        )
    )
    if has_metric and not has_dim:
        gaps.append("为 verified 指标登记可下钻维度")

    checks.append(
        ReadinessCheckVO(
            name="JOIN 已核验",
            passed=relation_verified,
            detail=("存在 verified 关系边" if relation_verified else "无 verified 关系边（星型 JOIN 不可用）"),
        )
    )
    if not relation_verified:
        gaps.append("核验至少 1 条关系边（FK）为 verified")

    l2 = l1 and has_metric and has_time and has_dim and relation_verified
    level = "L2" if l2 else ("L1" if l1 else "L0")

    return SchemaReadinessVO(
        schema_name=schema_name,
        level=level,
        checks=checks,
        gaps=gaps,
        table_total=table_total,
        table_verified=table_verified,
        column_total=column_total,
        column_annotated=column_annotated,
        verified_metric=str(metric["name"]) if has_metric else "",
        verified_metric_count=metric_count,
        relation_verified=relation_verified,
        freshness_tables=freshness_tables,
    )


async def evaluate_datasource(datasource_id: int, schema: str = "") -> DatasourceReadinessVO:
    """按数据源评估指定 schema（为空则全部），等级口径仅用于内部排序。"""
    async with session_scope() as db:
        datasource = await readiness_repo.get_datasource(db, datasource_id)
        ds_name = datasource.name if datasource else str(datasource_id)
        table_stats = await readiness_repo.table_stats_by_schema(db, datasource_id, schema)
        metrics = await readiness_repo.verified_metric_by_schema(db, datasource_id, schema)
        relation_schemas = await readiness_repo.verified_relation_schemas(db, datasource_id, schema)

    results: list[SchemaReadinessVO] = []
    for schema_name, stats in table_stats.items():
        results.append(
            evaluate_schema(
                schema_name,
                table_total=stats["table_total"],
                table_verified=stats["table_verified"],
                column_total=stats["column_total"],
                column_annotated=stats["column_annotated"],
                metric=metrics.get(schema_name),
                relation_verified=schema_name in relation_schemas,
                freshness_tables=stats.get("freshness_tables", 0),
            )
        )

    results.sort(key=lambda v: (-_LEVEL_ORDER[v.level], v.schema_name))
    top = max((_LEVEL_ORDER[v.level] for v in results), default=0)
    level = next((name for name, order in _LEVEL_ORDER.items() if order == top), "L0")
    return DatasourceReadinessVO(datasource=ds_name, level=level, schemas=results)
