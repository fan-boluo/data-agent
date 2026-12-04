"""评测 run 对比业务服务（指标 diff + 逐题修复/回归 + 提交内容对照）。"""

from __future__ import annotations

from typing import Any

from codegenx.ai_service.eval.compare.vo import (
    CaseComparePair,
    CaseUnchangedItem,
    CompareResponse,
    CompareSummary,
    MetricDiff,
)
from codegenx.ai_service.eval.run import service as run_service
from codegenx.ai_service.trace import spans as trace_service
from shared.exceptions.error_code import ErrorCode
from shared.exceptions.throw_utils import ThrowUtils

# 对比时逐题展示的指标（值越大越好，"缺数据"用 None 表示不比较）
_COMPARE_METRICS = ("ex", "ves", "valid_sql", "tool_success_rate", "avg_steps", "avg_duration_ms")


def _submitted_text(args: Any) -> str:
    """submit_answer 入参 → 提交文本（sql 优先，其次 answer）。"""
    if not isinstance(args, dict):
        return ""
    return str(args.get("sql") or args.get("answer") or "").strip()


async def compare_runs(run_id: int, target_id: int | None) -> CompareResponse:
    """对比：缺省比基线 run，传 target 即自由双 run 对比。"""
    run = await run_service.require_run(run_id)
    other_id = target_id or run.baseline_run_id
    if not other_id:
        ThrowUtils.throw(ErrorCode.PARAMS_ERROR, "未指定对比运行（无基线，也未传 target）")
    if other_id == run_id:
        ThrowUtils.throw(ErrorCode.PARAMS_ERROR, "不能与自身对比")
    other = await run_service.require_run(other_id)

    cur_metrics = run.metrics or {}
    other_metrics = other.metrics or {}
    metrics = {
        key: MetricDiff(current=cur_metrics.get(key), compare=other_metrics.get(key)) for key in _COMPARE_METRICS
    }
    cur_items = {i.case_id: i for i in await run_service.list_run_items(run_id)}
    other_items = {i.case_id: i for i in await run_service.list_run_items(other_id)}
    trace_ids = [i.trace_id or "" for i in cur_items.values()] + [i.trace_id or "" for i in other_items.values()]
    submissions = {
        trace_id: _submitted_text(args)
        for trace_id, args in (await trace_service.latest_tool_calls(trace_ids, "submit_answer")).items()
    }

    fixed: list[CaseComparePair] = []
    broken: list[CaseComparePair] = []
    unchanged: list[CaseUnchangedItem] = []
    for case_id, item in cur_items.items():
        old = other_items.get(case_id)
        if old is None or old.ex is None or item.ex is None:
            continue
        pair = CaseComparePair(
            case_id=case_id,
            question=item.question,
            compare_ex=old.ex,
            current_ex=item.ex,
            compare_error_type=old.error_type or "",
            current_error_type=item.error_type or "",
            compare_submission=submissions.get(old.trace_id or "", ""),
            current_submission=submissions.get(item.trace_id or "", ""),
        )
        if old.ex == 0 and item.ex == 1:
            fixed.append(pair)
        elif old.ex == 1 and item.ex == 0:
            broken.append(pair)
        else:
            unchanged.append(CaseUnchangedItem(case_id=case_id, question=item.question, ex=item.ex))
    return CompareResponse(
        run_id=run_id,
        run_name=run.name or "",
        compare_run_id=other_id,
        compare_run_name=other.name or "",
        compare_source="target" if target_id else "baseline",
        dataset_version_id=run.dataset_version_id,
        compare_dataset_version_id=other.dataset_version_id,
        metrics=metrics,
        fixed=fixed,
        broken=broken,
        unchanged=unchanged[:200],
        summary=CompareSummary(fixed=len(fixed), broken=len(broken), unchanged=len(unchanged)),
    )
