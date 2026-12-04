"""6 维汇总 + Markdown 报告渲染（纯函数，无 DB 依赖，可单测）。"""

from __future__ import annotations

from typing import Any

from codegenx.ai_service.eval.constants import CONTEXT_BREACH_RATIO, ITEM_FAILED
from shared.models.orm_utils import avg


def item_rows(rows: list[tuple[Any, Any]]) -> list[dict[str, Any]]:
    """(eval_run_items 实体, 题面实体) → 汇总/报告用的扁平行。"""
    return [
        {
            "case_id": item.case_id,
            "question": case.question,
            "ex": item.ex,
            "valid_sql": item.valid_sql,
            "status": item.status,
            "error_type": item.error_type,
            "detail": item.detail,
            "error": item.error,
            "steps": item.steps,
            "tool_calls": item.tool_calls,
            "tool_failures": item.tool_failures,
            "context_usage": item.context_usage,
            "duration_ms": item.duration_ms,
            "efficiency": item.efficiency,
            "table_recall": item.table_recall,
        }
        for item, case in rows
    ]


def run_row(run: Any) -> dict[str, Any]:
    """eval_runs 实体 → 报告渲染所需字段。"""
    return {
        "id": run.id,
        "name": run.name,
        "status": run.status,
        "case_total": run.case_total,
        "case_done": run.case_done,
        "case_failed": run.case_failed,
    }


def _human_metrics(reviews: list[dict[str, Any]]) -> dict[str, Any]:
    """人工标注汇总：分析/回复分均值、已复核题数、判定纠错标记数。"""
    analysis = [float(r["value"]) for r in reviews if r.get("name") == "analysis" and r.get("value") is not None]
    answer = [float(r["value"]) for r in reviews if r.get("name") == "answer" and r.get("value") is not None]
    return {
        "human_analysis_avg": avg(analysis),
        "human_answer_avg": avg(answer),
        "human_reviewed": len({r.get("trace_id") for r in reviews if r.get("trace_id")}),
        "misjudge_count": sum(1 for r in reviews if r.get("name") == "misjudge" and r.get("comment")),
    }


def aggregate(items: list[dict[str, Any]], reviews: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """逐题结果 → 汇总指标 + 失败归类。

    维度：正确率(EX) / error_type 分布 / 表召回率 / efficiency 计划成本 /
          平均步数 / 平均耗时；valid_sql 与工具、上下文维度保留供分析。
    reviews 传人工标注时附带人工分与纠错标记汇总。
    """
    scored = [i for i in items if i.get("ex") is not None]
    tool_calls = sum(int(i.get("tool_calls") or 0) for i in scored)
    tool_failures = sum(int(i.get("tool_failures") or 0) for i in scored)
    context = [float(i["context_usage"]) for i in scored if i.get("context_usage") is not None]
    error_types: dict[str, int] = {}
    for item in items:
        if item.get("status") == ITEM_FAILED:
            error_types["run_error"] = error_types.get("run_error", 0) + 1
        elif item.get("error_type"):
            key = item["error_type"]
            error_types[key] = error_types.get(key, 0) + 1
    # 表召回率：recall 有值即统计；满覆盖单独计数
    recalls = [
        float(i["table_recall"]["recall"])
        for i in items
        if isinstance(i.get("table_recall"), dict) and i["table_recall"].get("recall") is not None
    ]
    # efficiency 计划成本：仅采集到的题参与统计，cost_flag=high 单独计数
    effs = [i["efficiency"] for i in items if isinstance(i.get("efficiency"), dict)]
    ratios = [float(e["cost_ratio"]) for e in effs if e.get("cost_ratio") is not None]
    return {
        "ex": avg([float(i["ex"]) for i in scored]),
        "valid_sql": avg([float(i["valid_sql"] or 0) for i in scored]),
        # 工具成功率：失败次数 / 调用次数（无调用给 None，避免"没调工具"被算成 100%）
        "tool_success_rate": round(1 - tool_failures / tool_calls, 4) if tool_calls else None,
        "tool_calls": tool_calls,
        "tool_failures": tool_failures,
        "avg_steps": avg([float(i["steps"]) for i in scored if i.get("steps") is not None]),
        "avg_duration_ms": avg([float(i["duration_ms"]) for i in scored if i.get("duration_ms") is not None]),
        "context_usage_avg": avg(context),
        # 压缩率口径：上下文占用峰值超过 80% 的题占比（越高说明越依赖摘要压缩）
        "context_compress_ratio": (
            round(sum(1 for c in context if c >= CONTEXT_BREACH_RATIO) / len(context), 4) if context else None
        ),
        "table_recall_avg": avg(recalls),
        "recall_full_count": sum(
            1 for i in items if isinstance(i.get("table_recall"), dict) and not i["table_recall"].get("missing")
        ),
        "efficiency_collected": len(effs),
        "cost_ratio_avg": avg(ratios),
        "cost_high_count": sum(1 for e in effs if e.get("cost_flag") == "high"),
        "case_scored": len(scored),
        "error_types": error_types,
        **_human_metrics(reviews or []),
    }


def render_report(
    run: dict[str, Any],
    items: list[dict[str, Any]],
    metrics: dict[str, Any],
    reviews: list[dict[str, Any]] | None = None,
) -> str:
    """生成 Markdown 汇总报告：指标表 + 失败归因 + 失败题明细 + 人工复核（前端直接展示）。"""

    def fmt(value: Any, suffix: str = "") -> str:
        if value is None:
            return "-"
        if isinstance(value, float) and 0 <= value <= 1:
            return f"{value * 100:.1f}%{suffix}"
        return f"{value}{suffix}"

    lines = [
        f"# 评测报告 · {run.get('name') or run.get('id')}",
        "",
        f"- 状态：{run.get('status')}  题数：{run.get('case_total')}  "
        f"完成：{run.get('case_done')}  失败：{run.get('case_failed')}",
        "",
        "| 指标 | 值 |",
        "| --- | --- |",
        f"| 正确率 EX | {fmt(metrics.get('ex'))} |",
        f"| SQL 有效率 | {fmt(metrics.get('valid_sql'))} |",
        f"| 表召回率均值 | {fmt(metrics.get('table_recall_avg'))} |",
        f"| 计划成本比均值（efficiency 题） | {metrics.get('cost_ratio_avg') if metrics.get('cost_ratio_avg') is not None else '-'} |",
        f"| 工具成功率 | {fmt(metrics.get('tool_success_rate'))} |",
        f"| 平均步数 | {metrics.get('avg_steps') or '-'} |",
        f"| 平均耗时 | {round(metrics['avg_duration_ms'] / 1000, 1) if metrics.get('avg_duration_ms') else '-'} s |",
        f"| 上下文占用均值 | {fmt(metrics.get('context_usage_avg'))} |",
        f"| 上下文压缩率 | {fmt(metrics.get('context_compress_ratio'))} |",
        f"| 人工分析分均值 | {metrics.get('human_analysis_avg') if metrics.get('human_analysis_avg') is not None else '-'} |",
        f"| 人工回复分均值 | {metrics.get('human_answer_avg') if metrics.get('human_answer_avg') is not None else '-'} |",
        f"| 人工已复核题数 | {metrics.get('human_reviewed') or 0} |",
        f"| 判定纠错标记 | {metrics.get('misjudge_count') or 0} |",
        "",
    ]
    # 报告指标明细：表召回缺失 / 高成本题清单（供人工分析）
    recall_miss = [i for i in items if isinstance(i.get("table_recall"), dict) and i["table_recall"].get("missing")]
    if recall_miss:
        lines += [f"## 表召回缺失（{len(recall_miss)} 题）", ""]
        for item in recall_miss[:20]:
            miss = "、".join(item["table_recall"].get("missing") or [])
            lines.append(f"- case {item['case_id']}｜缺失 {miss}")
        lines.append("")
    if metrics.get("cost_high_count"):
        lines += [f"## 高成本题（cost_flag=high，{metrics['cost_high_count']} 题）", ""]
        for item in items:
            eff = item.get("efficiency") or {}
            if isinstance(eff, dict) and eff.get("cost_flag") == "high":
                lines.append(
                    f"- case {item['case_id']}｜pred {eff.get('pred_cost')} / "
                    f"gold {eff.get('gold_cost')} = {eff.get('cost_ratio')}"
                )
        lines.append("")
    error_types = metrics.get("error_types") or {}
    if error_types:
        lines += ["## 失败归因（error_type）", "", "| 类别 | 题数 |", "| --- | --- |"]
        lines += [f"| {k} | {v} |" for k, v in sorted(error_types.items(), key=lambda kv: -kv[1])]
        lines.append("")
    failed = [i for i in items if i.get("ex") == 0 or i.get("status") == ITEM_FAILED]
    if failed:
        lines += ["## 失败题目", ""]
        for item in failed[:20]:
            detail = (item.get("detail") or item.get("error") or "")[:160]
            lines.append(
                f"- case {item['case_id']}｜{item.get('error_type') or item.get('status')}｜"
                f"{(item.get('question') or '')[:60]}｜{detail}"
            )
        lines.append("")
    # 人工复核：按题聚合 analysis / answer 分与纠错标记
    if reviews:
        by_case: dict[int, dict[str, Any]] = {}
        for r in reviews:
            if r.get("case_id") is None:
                continue
            entry = by_case.setdefault(r["case_id"], {})
            if r.get("name") == "misjudge":
                entry["misjudge"] = r.get("comment") or ""
            else:
                entry[r.get("name") or ""] = r
        questions = {i["case_id"]: i.get("question") or "" for i in items}
        lines += [
            f"## 人工复核（{len(by_case)} 题）",
            "",
            "| 题目 | 分析分 | 回复分 | 纠错标记 | 评语 |",
            "| --- | --- | --- | --- | --- |",
        ]
        for case_id, entry in sorted(by_case.items()):
            question = (questions.get(case_id) or "")[:40]
            comment = (entry.get("analysis") or {}).get("comment") or (entry.get("answer") or {}).get("comment") or ""
            lines.append(
                f"| case {case_id} {question} "
                f"| {(entry.get('analysis') or {}).get('value') or '-'} "
                f"| {(entry.get('answer') or {}).get('value') or '-'} "
                f"| {entry.get('misjudge') or '-'} | {comment[:80]} |"
            )
        lines.append("")
    return "\n".join(lines)
