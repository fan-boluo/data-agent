"""人工复核业务服务（写 eval_scores 人工标注 + 触发报告重生成）。"""

from __future__ import annotations

from codegenx.ai_service.eval.review import repository as review_repo
from codegenx.ai_service.eval.review.request import ReviewRequest
from codegenx.ai_service.eval.review.vo import (
    PendingReviewItem,
    ReviewResultResponse,
    ReviewScoreInfo,
)
from codegenx.ai_service.eval.score import service as score_service
from shared.exceptions.error_code import ErrorCode
from shared.exceptions.throw_utils import ThrowUtils

# 人工标注写 eval_scores 的 evaluator 标识（与评测脚本 eval_script 区分）
_HUMAN_EVALUATOR = "human"

# 判定纠错标记：agent_correct=agent 实际正确但被判 0 / gold_wrong=金标准本身有误
_MISJUDGE_TYPES = ("agent_correct", "gold_wrong")


# ============================================================= 公共 API（供 run / compare 复用）


async def list_run_reviews(run_id: int) -> list[ReviewScoreInfo]:
    """run 内人工标注（按 trace 关联逐题，报告与详情页共用）。"""
    scores = await score_service.list_scores(await review_repo.run_trace_ids(run_id), _HUMAN_EVALUATOR)
    return [
        ReviewScoreInfo(
            trace_id=score.trace_id,
            case_id=score.case_id,
            name=score.name,
            value=score.value,
            comment=score.comment,
            created_at=score.created_at,
        )
        for score in scores
    ]


async def list_case_reviews(run_id: int, case_id: int) -> list[ReviewScoreInfo]:
    return [r for r in await list_run_reviews(run_id) if r.case_id == case_id]


# ============================================================= 人工复核


async def list_pending_reviews(run_id: int) -> list[PendingReviewItem]:
    """待复核清单：EX=0 且尚无人工标注的题（有 trace 才能标注）。"""
    from codegenx.ai_service.eval.run import service as run_service  # 延迟 import 避免循环

    await run_service.require_run(run_id)
    rows = await review_repo.pending_review_rows(run_id)
    reviewed = {
        score.trace_id
        for score in await score_service.list_scores([trace_id for _, trace_id, _ in rows], _HUMAN_EVALUATOR)
    }
    cases = {i.case_id: i for i in await run_service.list_run_items(run_id)}
    out: list[PendingReviewItem] = []
    for case_id, trace_id, error_type in rows:
        if trace_id in reviewed:
            continue
        info = cases.get(case_id)
        out.append(
            PendingReviewItem(
                case_id=case_id,
                trace_id=trace_id,
                error_type=error_type,
                case_code=info.case_code if info else "",
                question=info.question if info else "",
            )
        )
    return out


async def review_item(run_id: int, case_id: int, payload: ReviewRequest) -> ReviewResultResponse:
    """人工复核：写 eval_scores(evaluator='human') 并按最新标注刷新汇总指标与报告。"""
    from codegenx.ai_service.eval.run import service as run_service  # 延迟 import 避免循环

    item = await run_service.get_run_item_row(run_id, case_id)
    if not item.trace_id:
        ThrowUtils.throw(ErrorCode.PARAMS_ERROR, "该题无 trace，无法复核")
    if payload.misjudge and payload.misjudge not in _MISJUDGE_TYPES:
        ThrowUtils.throw(ErrorCode.PARAMS_ERROR, f"未知纠错标记：{payload.misjudge}")
    comment = payload.comment.strip()
    if payload.analysis_score is not None:
        await score_service.upsert_score(
            item.trace_id, case_id, _HUMAN_EVALUATOR, "analysis", payload.analysis_score, comment
        )
    if payload.answer_score is not None:
        await score_service.upsert_score(
            item.trace_id, case_id, _HUMAN_EVALUATOR, "answer", payload.answer_score, comment
        )
    if payload.misjudge:
        await score_service.upsert_score(item.trace_id, case_id, _HUMAN_EVALUATOR, "misjudge", None, payload.misjudge)
    await run_service.regenerate_report(run_id)  # 报告带出最新人工分
    reviews = await list_case_reviews(run_id, case_id)
    return ReviewResultResponse(run_id=run_id, case_id=case_id, reviews=reviews)
