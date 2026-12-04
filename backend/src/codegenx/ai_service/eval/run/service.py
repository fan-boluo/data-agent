"""评测运行业务服务（创建/查询/取消/逐题详情/报告重生成）。"""

from __future__ import annotations

from dataclasses import asdict

from codegenx.ai_service.eval.constants import (
    RUN_STATUS_CANCELLED,
    RUN_STATUS_PENDING,
    RUN_STATUS_QUEUED,
    RUN_STATUS_RUNNING,
)
from codegenx.ai_service.eval.dataset import service as dataset_service
from codegenx.ai_service.eval.review import service as review_service
from codegenx.ai_service.eval.run import aggregate
from codegenx.ai_service.eval.run import repository as run_repo
from codegenx.ai_service.eval.run import runner as _runner
from codegenx.ai_service.eval.run.request import RunCreateRequest
from codegenx.ai_service.eval.run.vo import (
    CancelRunResponse,
    RunCreateResponse,
    RunDetailResponse,
    RunInfo,
    RunItemDetailResponse,
    RunItemInfo,
)
from codegenx.ai_service.trace import spans as trace_service
from codegenx.ai_service.utils.config import config
from db.postgres.tables import telemetry as m
from shared.exceptions.error_code import ErrorCode
from shared.exceptions.throw_utils import ThrowUtils
from shared.models.orm_utils import utcnow

# ============================================================= 公共 API（跨子包调用）


async def require_run(run_id: int) -> RunInfo:
    """取 run，不存在抛 NOT_FOUND（供 review / compare 复用）。"""
    row = await run_repo.get_run(run_id)
    if row is None:
        ThrowUtils.throw(ErrorCode.NOT_FOUND_ERROR, "评测运行不存在")
    return RunInfo.model_validate(row)


def _item_info(item: m.EvalRunItem, case: m.EvalCase | m.EvalCaseVersion) -> RunItemInfo:
    """逐题结果实体 + 题面实体 → 列表项 VO。"""
    info = RunItemInfo.model_validate(item)
    info.case_code = case.case_code
    info.question = case.question
    info.difficulty = case.difficulty
    info.case_category = case.category
    info.answer_type = case.answer_type
    info.db_name = case.db_name
    return info


async def list_run_items(run_id: int) -> list[RunItemInfo]:
    """逐题结果 + 题面（run 内版本口径）。"""
    rows = await run_repo.list_items(run_id, limit=10_000)
    return [_item_info(item, case) for item, case in rows]


async def get_run_item_row(run_id: int, case_id: int) -> RunItemInfo:
    """单题结果行（不含 trace 明细与人工标注），供复核写标注前取 trace_id。"""
    row = await run_repo.get_item_detail(run_id, case_id)
    if row is None:
        ThrowUtils.throw(ErrorCode.NOT_FOUND_ERROR, "评测结果不存在")
    return _item_info(row[0], row[1])


# ============================================================= 评测任务


async def create_run(payload: RunCreateRequest) -> RunCreateResponse:
    """建 run（pending）→ 队列 worker 串行消费，返回 runId/name/datasetId 供前端轮询。"""
    if not config.eval_config.enabled:
        ThrowUtils.throw(ErrorCode.FORBIDDEN_ERROR, "评测功能已关闭（eval.enabled=false）")
    dataset = await dataset_service.get_dataset_ref(payload.dataset_id, payload.dataset_name)
    if payload.dataset_version_id:
        version = await dataset_service.require_version(payload.dataset_version_id)
        if version.dataset_id != dataset.id:
            ThrowUtils.throw(ErrorCode.PARAMS_ERROR, "版本不存在或不属于该题集")
    run = await run_repo.create_run(
        dataset_id=dataset.id,
        name=payload.name.strip() or f"{dataset.name}-{utcnow():%Y%m%d-%H%M%S}",
        baseline_run_id=payload.baseline_run_id,
        limit_count=payload.limit,
        dataset_version_id=payload.dataset_version_id,
    )
    _runner.ensure_worker()  # 入队后拉起 worker（常驻轮询，服务重启自动恢复遗留任务）
    return RunCreateResponse(
        run_id=run.id, name=run.name, dataset_id=dataset.id, dataset_version_id=run.dataset_version_id
    )


async def list_runs(dataset_id: int | None, status: str, limit: int) -> list[RunInfo]:
    return [RunInfo.model_validate(r) for r in await run_repo.list_runs(dataset_id, limit, status=status)]


async def get_run_detail(run_id: int) -> RunDetailResponse:
    """run 详情：进度 + 指标 + 逐题结果 + Markdown 报告。"""
    run = await require_run(run_id)
    items = await list_run_items(run_id)
    return RunDetailResponse(run=run, items=items)


async def cancel_run(run_id: int) -> CancelRunResponse:
    """取消任务：待执行/排队中直接置已取消；执行中协作式终止（已完成题保留）。"""
    run = await require_run(run_id)
    if run.status in (RUN_STATUS_PENDING, RUN_STATUS_QUEUED):
        await run_repo.update_run(run_id, status=RUN_STATUS_CANCELLED, ended_at=utcnow())
        return CancelRunResponse(run_id=str(run_id), status=RUN_STATUS_CANCELLED)
    if run.status == RUN_STATUS_RUNNING:
        await run_repo.set_cancel_requested(run_id, True)
    return CancelRunResponse(run_id=str(run_id), status=run.status)


# trace 明细响应只保留原协议字段（trace 域 DTO 与此一致）
async def get_run_item(run_id: int, case_id: int) -> RunItemDetailResponse:
    """单题详情：评分 + 题面/判定配置 + trace 链路明细 + 人工标注。"""
    item = await get_run_item_row(run_id, case_id)
    detail = await trace_service.get_trace_detail(item.trace_id or "")
    reviews = await review_service.list_case_reviews(run_id, case_id)
    return RunItemDetailResponse.model_validate(
        {
            **item.model_dump(),
            "spans": [asdict(span) for span in detail.spans],
            "semantics": [asdict(semantic) for semantic in detail.semantics],
            "reviews": [r.model_dump() for r in reviews],
        }
    )


async def get_run_report_md(run_id: int) -> str:
    """报告 Markdown 文本（供 router 以 attachment 下载）。"""
    run = await require_run(run_id)
    if not run.report_md:
        ThrowUtils.throw(ErrorCode.PARAMS_ERROR, "该运行尚无报告")
    return run.report_md


async def regenerate_report(run_id: int) -> RunInfo | None:
    """重新聚合指标与报告（人工标注后调用，不改 run 状态）。"""
    row = await run_repo.get_run(run_id)
    if row is None:
        return None
    items = aggregate.item_rows(await run_repo.list_items(run_id, limit=10_000))
    reviews = await review_service.list_run_reviews(run_id)
    review_dicts = [r.model_dump() for r in reviews]
    metrics = aggregate.aggregate(items, review_dicts)
    report_md = aggregate.render_report(aggregate.run_row(row), items, metrics, review_dicts)
    await run_repo.update_run(run_id, metrics=metrics, report_md=report_md)
    info = RunInfo.model_validate(row)
    info.metrics, info.report_md = metrics, report_md
    return info
