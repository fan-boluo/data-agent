"""G4 时间门禁：时间区间确定、作用列锁定与数据就绪校验。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from codegenx.ai_service.metric_query.constants import ErrorCode
from codegenx.ai_service.metric_query.gate.column import (
    ColumnResolution,
    check_column_access,
    check_hidden_ref,
)
from codegenx.ai_service.metric_query.gate.common import (
    as_date,
    fail_gate,
)
from codegenx.ai_service.metric_query.gate.context import GateContext, GateReport
from codegenx.ai_service.metric_query.gate.ir import (
    ColumnRef,
    ResolvedTime,
)
from codegenx.ai_service.metric_query.intention.intent import QueryIntent, TimeSpec
from codegenx.ai_service.metric_query.lookup import SemanticLookup
from codegenx.ai_service.metric_query.time_parser import parse_time
from codegenx.ai_service.semantic.semantic_meta import ColumnCard, MetricCard


@dataclass
class TimeResolution:
    """G4 时间解析产物：区间/粒度/时间列卡 + 自动补全标记与说明。"""

    resolved_time: ResolvedTime | None
    grain: str
    time_column: ColumnCard | None
    auto_time: bool
    notes: list[str]


def check_data_readiness(
    resolved_time: ResolvedTime | None,
    tables: list[str],
    freshness: Mapping[str, Any] | None,
    tolerance_days: int = 1,
) -> dict[str, Any] | None:
    """G4 数据就绪判定（纯函数）：查询结束日显著超出表最新可用日则返回冲突信息。

    - freshness 为 None/空 → 不启用门禁，返回 None（向后兼容）。
    - 键匹配支持 "schema.table" / "table" / 逻辑表名三种形式（大小写不敏感）。
    - 只检查能解析出日期的条目；无法解析的条目忽略（不因脏数据误伤）。
    - 查询 end 的日期 - 最新可用日 > tolerance_days → 视为数据未就绪。

    返回体含 latest/requested_end/table，供 QAError 生成可读提示与可用区间。
    """
    if not freshness or resolved_time is None:
        return None
    if not tables:
        return None
    normalized = {str(k).strip().lower(): v for k, v in freshness.items() if k is not None}
    if not normalized:
        return None

    requested_end: datetime = resolved_time.end
    if isinstance(requested_end, date) and not isinstance(requested_end, datetime):
        requested_end_date: date = requested_end
    else:
        requested_end_date = requested_end.date()

    for table_ref in tables:
        short = table_ref.split(".")[-1].strip().lower()
        lookup_keys = (table_ref.strip().lower(), short)
        latest_raw: Any = None
        for key in lookup_keys:
            if key in normalized:
                latest_raw = normalized[key]
                break
        if latest_raw is None:
            continue
        latest = as_date(latest_raw)
        if latest is None:
            continue
        if requested_end_date - latest > timedelta(days=int(tolerance_days)):
            return {
                "table": table_ref,
                "latest": latest.isoformat(),
                "requested_end": requested_end_date.isoformat(),
                "tolerance_days": int(tolerance_days),
            }
    return None


async def resolve_time_gate(
    intent: QueryIntent,
    lookup: SemanticLookup,
    ctx: GateContext,
    report: GateReport,
    metric_cards: list[MetricCard],
    resolution: ColumnResolution,
) -> TimeResolution:
    """G4 时间确定性：区间解析、时间字段锁定、默认补全与数据就绪检查。"""
    time_column: ColumnCard | None = None
    resolved_time = None
    grain = ""
    time_spec: TimeSpec | None = intent.time
    auto_time = False
    notes: list[str] = []
    has_time = time_spec is not None and bool(time_spec.preset or time_spec.start or time_spec.end)

    if resolution.detail_mode:
        # 明细无指标，无法提供 default_time_field：取选中列中首个 role=time 的列
        if has_time:
            start, end, resolved = parse_time(time_spec, tz_name=ctx.timezone)
            candidates = [*resolution.fields, *resolution.dimensions]
            for card in resolution.filter_cards:
                candidates.append(
                    ColumnRef(
                        schema=card.schema,
                        table=card.table,
                        column=card.name,
                        data_type=card.data_type,
                        role=card.role,
                        logical=card.name,
                    )
                )
            time_ref = next((ref for ref in candidates if ref.role == "time"), None)
            if time_ref is None:
                notes.append("明细查询未选中时间列，已忽略时间条件")
            else:
                check_hidden_ref(time_ref, "时间字段", report, ctx.column_policy)
                resolved_time = ResolvedTime(
                    start=start,
                    end=end,
                    preset=resolved.get("preset", ""),
                    basis=resolved.get("basis", ""),
                    grain=resolved.get("grain", ""),
                    timezone=resolved.get("timezone", ctx.timezone),
                    column=time_ref,
                )
        # 未给时间时不补默认时间；明细不生成时间粒度分组
    else:
        if has_time:
            grain = time_spec.grain
        elif metric_cards:
            # 未给时间：按指标 default_time_field + 平台默认预设补全
            declared = [c.default_time_field for c in metric_cards if c.default_time_field]
            if not declared:
                fail_gate(
                    report,
                    "G4",
                    ErrorCode.E_TIME_UNDEFINED,
                    "未提供时间，且指标未绑定默认时间字段",
                    hint="请让用户明确时间范围，或在语义层补充 default_time_field",
                )
            if len(set(declared)) > 1:
                fail_gate(
                    report,
                    "G4",
                    ErrorCode.E_TIME_UNDEFINED,
                    "多指标默认时间字段不一致，无法自动补全",
                    hint="请显式给出时间范围",
                )
            time_spec = TimeSpec(preset=ctx.default_preset)
            auto_time = True

        if time_spec is not None and (time_spec.preset or time_spec.start or time_spec.end):
            start, end, resolved = parse_time(time_spec, tz_name=ctx.timezone)
            # 时间字段：指标 default_time_field 优先；无指标时退到唯一 role=time 列
            declared = [c.default_time_field for c in metric_cards if c.default_time_field]
            if len(set(declared)) > 1:
                fail_gate(
                    report,
                    "G4",
                    ErrorCode.E_TIME_UNDEFINED,
                    "多指标默认时间字段不一致，无法确定时间作用列",
                    hint="请拆分查询或统一指标的 default_time_field",
                )
            field_name = declared[0] if declared else ""
            time_names = await lookup.column_names("time")
            if not field_name and len(time_names) == 1:
                field_name = time_names[0]
            if not field_name:
                fail_gate(
                    report,
                    "G4",
                    ErrorCode.E_TIME_UNDEFINED,
                    "时间已给出，但无法确定作用于哪个时间字段",
                    candidates=time_names[:20],
                    hint="请在语义层为指标绑定 default_time_field",
                )
            matches = await lookup.match_columns(field_name)
            matches = [c for c in matches if c.role == "time"]
            if not matches:
                fail_gate(
                    report,
                    "G4",
                    ErrorCode.E_TIME_UNDEFINED,
                    f"时间字段无法解析或无 role=time: {field_name}",
                    candidates=time_names[:20],
                    hint="时间过滤只作用于 role=time 的列",
                )
            distinct = {(c.schema, c.table, c.name) for c in matches}
            if len(distinct) > 1:
                fail_gate(
                    report,
                    "G4",
                    ErrorCode.E_TIME_UNDEFINED,
                    f"时间字段不唯一: {field_name}",
                    candidates=[f"{c.schema}.{c.table}.{c.name}" for c in matches],
                )
            time_column = matches[0]
            check_column_access([time_column], "时间字段", report, ctx.column_policy)
            if time_column.table_status != "verified":
                fail_gate(
                    report,
                    "G4",
                    ErrorCode.E_TIME_UNDEFINED,
                    f"时间字段所属表未审核: {time_column.schema}.{time_column.table}",
                    candidates=[f"{time_column.schema}.{time_column.table}.{time_column.name}"],
                    hint="请先完成表级 verified 审核",
                )
            resolved_time = ResolvedTime(
                start=start,
                end=end,
                preset=resolved.get("preset", ""),
                basis=resolved.get("basis", ""),
                grain=resolved.get("grain", "") or grain,
                timezone=resolved.get("timezone", ctx.timezone),
                column=ColumnRef(
                    schema=time_column.schema,
                    table=time_column.table,
                    column=time_column.name,
                    data_type=time_column.data_type,
                    role=time_column.role,
                    logical=field_name,
                ),
            )
            grain = resolved_time.grain

    # G4 数据就绪：探测时间字段所在表的最新批次时间，查询结束日显著超出即判定未就绪。
    # 探测经 lookup 取数（生产实现按约定批次列探针，静态实现返回空 = 不启用）。
    if resolved_time is not None:
        tc = resolved_time.column
        table_ref = f"{tc.schema}.{tc.table}" if tc.schema else tc.table
        freshness = await lookup.table_freshness([(tc.schema, tc.table)])
        readiness = check_data_readiness(resolved_time, [table_ref], freshness, ctx.freshness_tolerance_days)
        if readiness:
            latest = readiness["latest"]
            fail_gate(
                report,
                "G4",
                ErrorCode.E_DATA_NOT_READY,
                f"数据未就绪：{readiness['table']} 最新可用日期为 {latest}，查询结束日为 {readiness['requested_end']}",
                hint=f"请把时间范围调整到 {latest} 之前，或稍后重试（数据 T+1 更新）",
            )
    report.add("G4", True, message="未使用时间维度" if resolved_time is None else "")
    return TimeResolution(
        resolved_time=resolved_time,
        grain=grain,
        time_column=time_column,
        auto_time=auto_time,
        notes=notes,
    )
