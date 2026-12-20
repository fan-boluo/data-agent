"""解析门禁编排：QueryIntent → ResolvedQuery（G1–G11）。

门禁 = 带校验的解析：各门禁（同目录按职责拆分，编号对齐《问数设计.md》§6）
在解析逻辑名、锁定时间、规划 JOIN 的同时完成校验，产物 ResolvedQuery 直接作为
契约编译器的输入。本文件只负责编排、短路与报告汇总：

  - run_gates：单遍解析（给定 GateContext，含已注入的权限环境），不产生权限 I/O；
  - resolve_query：编译用例入口，内部完成"先解析出参与表 → 解析权限环境 → 带权限
    重跑"的两遍编排，调用方无需了解门禁 internals。

语义取数全部经 SemanticLookup 定向访问，同一实例贯穿两遍门禁，缓存命中不重复查库。
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from codegenx.ai_service.metric_query.constants import ErrorCode, QAError
from codegenx.ai_service.metric_query.gate.caliber import check_caliber_gate, check_caliber_routing
from codegenx.ai_service.metric_query.gate.column import resolve_query_columns
from codegenx.ai_service.metric_query.gate.context import GateContext, GateReport, QueryResolution
from codegenx.ai_service.metric_query.gate.filter import resolve_filter_values
from codegenx.ai_service.metric_query.gate.ir import ResolvedQuery
from codegenx.ai_service.metric_query.gate.join import build_join_plan
from codegenx.ai_service.metric_query.gate.metric import (
    check_metric_expressions,
    render_resolved_metrics,
    resolve_metric_cards,
)
from codegenx.ai_service.metric_query.gate.output import resolve_havings, resolve_output_orders, resolve_security_limit
from codegenx.ai_service.metric_query.gate.permission import check_permission_gate
from codegenx.ai_service.metric_query.gate.time import resolve_time_gate
from codegenx.ai_service.metric_query.intention.intent import QueryIntent
from codegenx.ai_service.metric_query.lookup import SemanticLookup
from shared import log


async def resolve_permission_env(
    *,
    user_id: str,
    datasource_id: int,
    tables: list[str],
    stage: str,
) -> Any:
    """解析当前用户的权限环境（行范围 + 列策略 + 权限版本），统一翻译为契约错误协议。

    fail-closed：required 策略无范围（PermissionScopeDeniedError）→ E_PERMISSION_DENIED
    并保留原因；权限服务不可用（任意异常）同样拒绝，绝不退化成"不限制"。
    stage 仅用于日志区分编译期 / 执行期复核。
    """
    from codegenx.ai_service.semantic.policy import permission_service
    from codegenx.ai_service.semantic.policy.permission_error import PermissionScopeDeniedError

    try:
        return await permission_service.resolve_permissions(
            user_id=str(user_id or ""), datasource_id=datasource_id, tables=tables
        )
    except QAError:
        raise
    except PermissionScopeDeniedError as exc:
        raise QAError(ErrorCode.E_PERMISSION_DENIED, exc.message, hint=exc.hint, retryable=False) from exc
    except Exception as exc:  # noqa: BLE001 - 权限解析不可用必须 fail-closed
        log.warning("metric-query permission resolution failed at {} (fail-closed): {}", stage, exc)
        raise QAError(
            ErrorCode.E_PERMISSION_DENIED,
            "权限解析失败，契约拒绝编译" if stage == "compile" else "权限复核失败，契约不可执行",
            hint="请稍后重试或联系管理员检查权限配置",
            retryable=False,
        ) from exc


async def resolve_query(
    intent: QueryIntent,
    lookup: SemanticLookup,
    ctx: GateContext,
    *,
    user_id: str = "",
) -> QueryResolution:
    """编译用例入口：两遍解析，产出已注入权限环境的 ResolvedQuery。

    第一遍只确定参与表（base + JOIN），第二遍带权限环境重跑；两遍复用同一 lookup，
    权限解析是唯一的额外 I/O。不通过抛 QAError。
    """
    resolved, _ = await run_gates(intent, lookup, ctx)
    permission_env = await resolve_permission_env(
        user_id=user_id, datasource_id=lookup.datasource_id, tables=resolved.tables, stage="compile"
    )
    perm_ctx = replace(
        ctx,
        row_scope=permission_env.row_scope,
        column_policy=permission_env.column_policy,
        permission_version=permission_env.permission_version,
    )
    resolved, report = await run_gates(intent, lookup, perm_ctx)
    return QueryResolution(resolved=resolved, report=report, permission_env=permission_env)


async def run_gates(
    intent: QueryIntent,
    lookup: SemanticLookup,
    ctx: GateContext,
) -> tuple[ResolvedQuery, GateReport]:
    """单遍解析：按 G1–G11 顺序校验并产出归一化查询；不通过抛 QAError。

    GateContext 须已携带权限环境（row_scope / column_policy / permission_version）；
    需要平台解析权限时走 resolve_query。
    """
    report = GateReport()

    # ── G1 完整性 ─────────────────────────────────────────
    try:
        intent.check_completeness()
    except QAError as exc:
        report.add("G1", False, exc.code.value, exc.message)
        exc.gate_report = report
        raise
    report.add("G1", True)

    # ── G2/G3 名称解析与角色匹配 ──────────────────────────
    metric_cards = await resolve_metric_cards(intent, lookup, report)
    detail_mode = bool(not metric_cards and intent.fields)
    resolution = await resolve_query_columns(intent, lookup, ctx, report, metric_cards, detail_mode)

    # ── G4 时间确定性 ─────────────────────────────────────
    time_res = await resolve_time_gate(intent, lookup, ctx, report, metric_cards, resolution)
    resolved_time = time_res.resolved_time
    grain = time_res.grain
    notes = list(time_res.notes)

    # ── B4 版本路由：口径生效日跨区间检查 ──────────────────
    notes.extend(check_caliber_routing(metric_cards, resolved_time, report))

    # ── G5 值域校验 ───────────────────────────────────────
    resolved_filters, filter_notes = resolve_filter_values(intent, resolution, report)
    notes.extend(filter_notes)

    # ── 指标表达式渲染（公式树派生 / 基础度量） ────────────
    metrics = await render_resolved_metrics(lookup, ctx, report, metric_cards, time_res.time_column)

    # ── G6 JOIN 合法性 ────────────────────────────────────
    join_res = await build_join_plan(
        lookup, ctx, report, metrics, resolution, resolved_filters, resolved_time
    )

    # ── G7 口径一致性 + G8 权限注入 ───────────────────────
    check_caliber_gate(intent, metrics, report, notes)
    perm = await check_permission_gate(ctx, lookup, report, join_res.tables)

    # ── G9 安全 ───────────────────────────────────────────
    limit = resolve_security_limit(intent, ctx, report, notes)

    # ── G10 表达力 + G11 自检（HAVING 受限模板 / 排序合法性）──
    check_metric_expressions(metrics, report)
    havings = resolve_havings(intent, metrics, detail_mode, report, notes)
    orders = resolve_output_orders(intent, metrics, resolution, grain, time_res.time_column, report)

    if time_res.auto_time:
        notes.append(
            f"未提供时间，已按指标默认时间字段补全 {resolved_time.preset} 区间"
            if resolved_time
            else "未提供时间，按平台默认口径补全"
        )

    resolved_query = ResolvedQuery(
        datasource=lookup.datasource,
        datasource_id=lookup.datasource_id,
        base_schema=join_res.base[0],
        base_table=join_res.base[1],
        base_primary_key=join_res.base_pk,
        metrics=metrics,
        dimensions=resolution.dimensions,
        fields=resolution.fields,
        detail=detail_mode,
        filters=resolved_filters,
        time=resolved_time,
        grain=grain,
        grain_column=resolved_time.column if (resolved_time and grain) else None,
        orders=orders,
        limit=limit,
        join_plan=join_res.join_plan,
        tables=join_res.tables,
        compare=intent.compare or "",
        notes=notes,
        havings=havings,
        row_scope=perm.row_scope_filters,
        column_policy=perm.column_policy_dict,
        permission_version=perm.permission_version,
    )
    return resolved_query, report
