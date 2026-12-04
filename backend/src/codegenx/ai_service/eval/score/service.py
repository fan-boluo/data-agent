"""评测评分器（docs/标准题集设计.md 第 4 章）——服务端与 CLI 共用的唯一真源。

判定口径（提交制，LiveSQLBench submit 模式）：
  正确性（ex）   模型通过 submit_answer 提交的最终答案（SQL 题=提交 SQL 执行结果、
                 文本题=提交文本）与入库固化的 expected_result 按 4.3 比对一致（1/0）
  error_type    失败分类（§4.6）：自动判定项 + 人工复核项；未提交 → response_type_error
  valid_sql     至少一条 execute_postgresql 成功执行（SQL 题报告指标）
  efficiency    可选计划成本指标（§4.4，efficiency=true 才采集，仅报告不判错）
  table_recall  表召回率（§2.7，模型 SQL 覆盖 tables_used，仅报告不判错）
gold 来源：只读 eval_cases.expected_result（入库时固化，评分不再执行 gold SQL，§4.5）。
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import asyncpg

from codegenx.ai_service.eval.score import compare
from codegenx.ai_service.eval.score import repository as score_repo
from codegenx.ai_service.eval.score.dto import (
    EvalScoreDTO,
    EvalScoreInputDTO,
    ScoreResultDTO,
)
from codegenx.ai_service.trace import ToolCallDTO
from codegenx.ai_service.trace import spans as trace_service
from codegenx.ai_service.utils.config import config

# 评分写回 eval_scores 的 evaluator 标识（与人工复核 human 区分）
_EVAL_EVALUATOR = "evaluator"


def _loads(value: Any) -> Any:
    """jsonb 读回可能是 str（连接未注册 json codec），统一反序列化。"""
    return json.loads(value) if isinstance(value, str) else value


# ============================================================= 业务库取数（供题集入库复用）


async def read_rows(db_name: str, sql: str) -> tuple[list[dict[str, Any]] | None, str | None]:
    """业务库只读取行（题集参考结果回填复用）；返回 (行, 错误)。"""
    return await score_repo.fetch_all(db_name, sql)


async def read_scalar(db_name: str, sql: str) -> tuple[Any, str | None]:
    """业务库只读取单值（题集参考结果行数校验复用）；返回 (值, 错误)。"""
    return await score_repo.fetch_scalar(db_name, sql)


def _default_window() -> int:
    return int(config.eval_config.default_window)


def _max_rows() -> int:
    """执行层单次结果硬上限（§4.2）；截断不作为判错依据（比对窗口另行截断）。"""
    return max(1, int(config.eval_config.max_result_rows))


def _classify_sql_error(exc: Exception | None) -> str:
    """把执行异常映射到 error_type（自动判定项）。"""
    if exc is None:
        return "execution_error"
    msg = str(exc).lower()
    if isinstance(exc, (asyncio.TimeoutError, asyncpg.exceptions.QueryCanceledError)) or "timeout" in msg:
        return "timeout"
    if isinstance(exc, asyncpg.PostgresError) and getattr(exc, "sqlstate", "") == "42601":
        return "syntax_error"
    if "syntax" in msg:
        return "syntax_error"
    return "execution_error"


def _efficiency_metrics(gold_cost: float | None, pred_cost: float | None, threshold: float) -> dict[str, Any] | None:
    """成本指标：cost_ratio=pred/gold（gold 为 0 或缺失记 null），超阈值标 high；仅报告不判错。"""
    if gold_cost is None and pred_cost is None:
        return None
    ratio = None
    if gold_cost and pred_cost is not None:
        ratio = round(pred_cost / gold_cost, 4)
    flag = "high" if (ratio is not None and ratio > threshold) else ""
    return {"gold_cost": gold_cost, "pred_cost": pred_cost, "cost_ratio": ratio, "cost_flag": flag}


async def _collect_eff(
    db_name: str,
    sqls: list[tuple[str, str, str]],
    case: dict[str, Any],
) -> dict[str, Any] | None:
    """efficiency=true 时采集计划成本（§4.4，序列成本之和口径，含探查 SQL）。"""
    if not case.get("efficiency") or not db_name:
        return None
    pred_sqls: list[str] = []
    for sql, _, _ in sqls:
        if sql not in pred_sqls:
            pred_sqls.append(sql)
    gold_sql = (case.get("sql_query") or "").strip()
    if not pred_sqls and not gold_sql:
        return None
    gold = await score_repo.sum_explain_cost(db_name, [gold_sql]) if gold_sql else None
    pred = await score_repo.sum_explain_cost(db_name, pred_sqls) if pred_sqls else None
    metrics = _efficiency_metrics(gold, pred, float(config.eval_config.efficiency_cost_ratio_threshold))
    if metrics and pred_sqls:
        metrics["pred_sql_count"] = len(pred_sqls)  # 多 SQL 时 ratio 是序列成本比
    return metrics


def _sql_attempts(calls: list[ToolCallDTO]) -> list[tuple[str, str, str]]:
    """execute_postgresql 调用序列 → (sql, 库名, 状态)；空 SQL 不入候选。"""
    out: list[tuple[str, str, str]] = []
    for call in calls:
        args = _loads(call.tool_args) or {}
        sql = str(args.get("sql") or "").strip()
        if sql:
            out.append(
                (
                    sql,
                    str(args.get("datasource") or args.get("db_name") or ""),
                    "ok" if call.success else "error",
                )
            )
    return out


def _submissions(calls: list[ToolCallDTO]) -> list[tuple[str, str]]:
    """submit_answer 调用序列 → (sql, answer)；空提交（参数校验被拒）不入候选。"""
    out: list[tuple[str, str]] = []
    for call in calls:
        args = _loads(call.tool_args) or {}
        item = (str(args.get("sql") or "").strip(), str(args.get("answer") or "").strip())
        if item[0] or item[1]:
            out.append(item)
    return out


async def score_case(trace_id: str, case: dict[str, Any]) -> ScoreResultDTO:
    """单条评分（提交制）。按 answer_type 路由（类型只由 answer_type 决定，§4.1）。

    判对对象唯一：submit_answer 的最后一笔提交；无有效提交判 response_type_error。
    valid_sql / table_recall / efficiency 为报告指标，统计全体 execute_postgresql（含探查）。
    """
    answer_type = (case.get("answer_type") or "sql").lower()
    sqls = _sql_attempts(await trace_service.list_tool_calls(trace_id, "execute_postgresql"))
    submits = _submissions(await trace_service.list_tool_calls(trace_id, "submit_answer"))

    # ── 文本题（§4.7）：过程 SQL 不影响判定，未提交判 response_type_error ──
    if answer_type == "text":
        answer = submits[-1][1] if submits else ""
        if not answer:
            return ScoreResultDTO(error_type="response_type_error", detail="文本题未通过 submit_answer 提交最终回答")
        res = compare.check_text(answer, _loads(case.get("text_config")) or {})
        if res["passed"]:
            return ScoreResultDTO(ex=1.0, detail="提交回答要点覆盖（待人工复核）")
        return ScoreResultDTO(error_type="business_misunderstood", detail=res["detail"])

    # ── SQL 题 ──
    expected = _loads(case.get("expected_result"))
    if not expected:
        return ScoreResultDTO(skipped=True, detail="expected_result 缺失（题目未完成入库），跳过评分")
    compare_cfg = _loads(case.get("sql_compare")) or {}
    # valid_sql：至少一条过程 SQL 成功执行（报告指标，与提交成败无关）
    valid = 1.0 if any(status == "ok" for _, _, status in sqls) else 0.0
    # 表召回率（§2.7）：全体 SQL（含探查）覆盖 tables_used 的比例
    recall = compare.check_table_coverage([sql for sql, _, _ in sqls], _loads(case.get("tables_used")) or [])
    submit_sql = submits[-1][0] if submits else ""
    if not submit_sql:
        return ScoreResultDTO(
            valid=valid,
            table_recall=recall,
            error_type="response_type_error",
            detail="SQL 题未通过 submit_answer 提交最终 SQL",
        )

    # 目标业务库：最后一次 execute_postgresql 的库，缺省回落题目库
    db_name = next((db for _, db, _ in reversed(sqls) if db), case.get("db_name") or "")
    if not db_name:
        return ScoreResultDTO(
            valid=valid, table_recall=recall, error_type="execution_error", detail="无法确定目标业务库"
        )
    efficiency = await _collect_eff(db_name, sqls, case)
    base = {"valid": valid, "table_recall": recall, "efficiency": efficiency}
    # 只执行提交的 SQL 与 expected 比对（中间结果不比）
    pred_rows, exc = await score_repo.execute_rows(db_name, submit_sql, _max_rows())
    if pred_rows is None:
        return ScoreResultDTO(
            **base, error_type=_classify_sql_error(exc), detail=f"提交 SQL 执行失败：{str(exc)[:300]}"
        )
    res = compare.compare_results(
        expected, compare_cfg, pred_rows, ref_tz_name="Asia/Shanghai", default_window=_default_window()
    )
    if res["passed"]:
        return ScoreResultDTO(**base, ex=1.0, pred_rows=len(pred_rows))
    return ScoreResultDTO(
        **base, error_type=res["error_type"] or "business_misunderstood", detail=res["detail"], pred_rows=len(pred_rows)
    )


async def write_scores(trace_id: str, case_id: int, result: ScoreResultDTO) -> None:
    """写回评分结果（eval_scores，evaluator='eval_script'）。

    efficiency / table_recall 作为报告指标随评分落 eval_scores（comment 存 JSON 明细）。
    """
    rows: list[EvalScoreInputDTO] = [
        EvalScoreInputDTO(case_id=case_id, name="EX", value=result.ex, comment=result.error_type),
        EvalScoreInputDTO(case_id=case_id, name="valid_sql", value=result.valid),
        EvalScoreInputDTO(case_id=case_id, name="error_type", value=None, comment=result.error_type),
    ]
    if result.detail:
        rows.append(EvalScoreInputDTO(case_id=case_id, name="detail", value=None, comment=result.detail[:1000]))
    if isinstance(result.table_recall, dict):
        rows.append(
            EvalScoreInputDTO(
                case_id=case_id,
                name="table_recall",
                value=result.table_recall.get("recall"),
                comment=json.dumps(result.table_recall, ensure_ascii=False),
            )
        )
    if isinstance(result.efficiency, dict):
        rows.append(
            EvalScoreInputDTO(
                case_id=case_id,
                name="efficiency",
                value=None,
                comment=json.dumps(result.efficiency, ensure_ascii=False),
            )
        )
    await score_repo.replace_scores(trace_id, _EVAL_EVALUATOR, rows)


async def list_scores(trace_ids: list[str], evaluator: str) -> list[EvalScoreDTO]:
    """指定 trace 集合内某 evaluator 的评分行（人工复核/报告复用）。"""
    return [
        EvalScoreDTO(
            id=row.id,
            trace_id=row.trace_id,
            case_id=row.case_id,
            name=row.name,
            value=row.value,
            comment=row.comment or "",
            evaluator=row.evaluator,
            created_at=row.created_at,
        )
        for row in await score_repo.scores(trace_ids, evaluator)
    ]


async def upsert_score(
    trace_id: str,
    case_id: int | None,
    evaluator: str,
    name: str,
    value: float | None,
    comment: str = "",
) -> None:
    """同名评分覆盖写（同 trace + evaluator + name 只保留最新结论）。"""
    await score_repo.upsert_score(trace_id, case_id, evaluator, name, value, comment)
