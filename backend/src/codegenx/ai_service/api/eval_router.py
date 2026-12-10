"""评测平台管理端 API（/api/admin/eval/*，管理员）。

路由层只做：HTTP 路由注册、参数解析（路径参数/Query/Form/File）、
直接调用各 domain/service.py 函数、包一层 success() 或让 BusinessException 抛到
全局异常处理器。业务逻辑全部在 eval/<domain>/service.py。

分层：
  eval_router（路由层：FastAPI 端点 + 参数解析 + 调 service）
    ↓
  eval/<domain>/service.py（业务逻辑 + 业务异常）
    ↓
  eval/<domain>/repository.py（数据访问层）

DTO 约定：
  入参在 eval/<domain>/request.py、出参在 eval/<domain>/vo.py、内部结果在 dto.py；
  响应统一 success() 包装为 BaseResponse[T]，router 用 response_model 标注 T。

能力清单：
  ① GET  /datasets                 题集列表
     POST /datasets                新建题集
     PATCH/DELETE /datasets/{id}   编辑/删除题集
  ② GET/POST /datasets/{id}/versions       版本列表 / 发布版本
     GET  /versions/{id}           版本详情
     GET  /versions/{id}/diff      版本间 diff（against 缺省=与当前草稿比较）
  ③ GET  /datasets/{id}/cases      题目分页列表
     GET  /cases/{id}              单题全量
     PATCH/DELETE /cases/{id}      编辑/删除
     POST /datasets/{id}/cases/import        上传题集 JSON 导入
     POST /cases/{id}/verify       单题校验
  ④ POST /runs                     新建评测任务（落库排队）
     GET  /runs                    任务列表
     GET  /runs/{id}               任务详情（进度 + 指标 + 逐题结果 + 报告）
     POST /runs/{id}/cancel        取消任务
     GET  /runs/{id}/items/{caseId}          单题详情（评分 + 链路 + 人工标注）
     GET  /runs/{id}/report/download         报告下载（Markdown 文件）
  ⑤ GET  /runs/{id}/compare        对比（默认基线；?target= 自由双 run）
  ⑥ GET  /runs/{id}/review/pending         待复核清单
     POST /runs/{id}/items/{caseId}/review  人工复核
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import PlainTextResponse

from codegenx.ai_service.eval.case import service as case_service
from codegenx.ai_service.eval.case.request import CaseListRequest, CaseUpdateRequest
from codegenx.ai_service.eval.case.vo import (
    CaseDetail,
    CasePageResponse,
    ImportResultResponse,
    VerifyResultResponse,
)
from codegenx.ai_service.eval.compare import service as compare_service
from codegenx.ai_service.eval.compare.vo import CompareResponse
from codegenx.ai_service.eval.dataset import service as dataset_service
from codegenx.ai_service.eval.dataset.request import (
    DatasetUpsertRequest,
    VersionPublishRequest,
)
from codegenx.ai_service.eval.dataset.vo import (
    DatasetResponse,
    DatasetVersionResponse,
    VersionDiffResponse,
)
from codegenx.ai_service.eval.review import service as review_service
from codegenx.ai_service.eval.review.request import ReviewRequest
from codegenx.ai_service.eval.review.vo import PendingReviewItem, ReviewResultResponse
from codegenx.ai_service.eval.run import service as run_service
from codegenx.ai_service.eval.run.request import RunCreateRequest
from codegenx.ai_service.eval.run.vo import (
    CancelRunResponse,
    RunCreateResponse,
    RunDetailResponse,
    RunInfo,
    RunItemDetailResponse,
)
from codegenx.gateway.middleware.auth import require_role
from codegenx.user_service.role.role_enum import UserRole
from shared.schema.common import BaseResponse
from shared.utils.result_utils import success

eval_router = APIRouter(
    prefix="/admin/eval",
    tags=["eval-admin"],
    dependencies=[Depends(require_role(UserRole.ADMIN))],
)


# ============================================================= 题集管理


@eval_router.get("/datasets", response_model=BaseResponse[list[DatasetResponse]])
async def list_datasets():
    return success(data=await dataset_service.list_datasets())


@eval_router.post("/datasets", response_model=BaseResponse[DatasetResponse])
async def create_dataset(payload: DatasetUpsertRequest):
    return success(data=await dataset_service.create_dataset(payload))


@eval_router.patch("/datasets/{dataset_id}", response_model=BaseResponse[DatasetResponse])
async def update_dataset(dataset_id: int, payload: DatasetUpsertRequest):
    return success(data=await dataset_service.update_dataset(dataset_id, payload))


@eval_router.delete("/datasets/{dataset_id}", response_model=BaseResponse[bool])
async def delete_dataset(dataset_id: int):
    await dataset_service.delete_dataset(dataset_id)
    return success(True)


# ============================================================= 题集版本


@eval_router.post("/datasets/{dataset_id}/versions", response_model=BaseResponse[DatasetVersionResponse])
async def publish_version(dataset_id: int, payload: VersionPublishRequest):
    return success(data=await dataset_service.publish_version(dataset_id, payload))


@eval_router.get("/datasets/{dataset_id}/versions", response_model=BaseResponse[list[DatasetVersionResponse]])
async def list_versions(dataset_id: int):
    return success(data=await dataset_service.list_versions(dataset_id))


@eval_router.get("/versions/{version_id}", response_model=BaseResponse[DatasetVersionResponse])
async def get_version(version_id: int):
    return success(data=await dataset_service.get_version(version_id))


@eval_router.get("/versions/{version_id}/diff", response_model=BaseResponse[VersionDiffResponse])
async def diff_version(version_id: int, against: int | None = Query(default=None)):
    return success(data=await dataset_service.diff_version(version_id, against))


# ============================================================= 题目管理


@eval_router.get("/datasets/{dataset_id}/cases", response_model=BaseResponse[CasePageResponse])
async def list_dataset_cases(dataset_id: int, query: CaseListRequest = Depends()):
    return success(data=await case_service.list_dataset_cases(dataset_id, query))


@eval_router.get("/cases/{case_id}", response_model=BaseResponse[CaseDetail])
async def get_case(case_id: int):
    return success(data=await case_service.get_case(case_id))


@eval_router.patch("/cases/{case_id}", response_model=BaseResponse[CaseDetail])
async def update_case(case_id: int, payload: CaseUpdateRequest):
    return success(data=await case_service.update_case(case_id, payload))


@eval_router.delete("/cases/{case_id}", response_model=BaseResponse[bool])
async def delete_case(case_id: int):
    await case_service.delete_case(case_id)
    return success(True)


@eval_router.post("/datasets/{dataset_id}/cases/import", response_model=BaseResponse[ImportResultResponse])
async def import_cases(
    dataset_id: int,
    file: UploadFile = File(...),
    status: str = Form(default=""),
):
    """上传题集 JSON（顶层数组）导入；复用 case service 全链路。"""
    raw = await file.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("utf-8", errors="replace")
    return success(data=await case_service.import_cases(dataset_id, text, status=status))


@eval_router.post("/cases/{case_id}/verify", response_model=BaseResponse[VerifyResultResponse])
async def verify_case(case_id: int):
    return success(data=await case_service.verify_case(case_id))


# ============================================================= 评测任务


@eval_router.post("/runs", response_model=BaseResponse[RunCreateResponse])
async def create_run(payload: RunCreateRequest):
    """建评测任务（pending）→ 队列 worker 串行消费，返回 runId 供前端轮询。"""
    return success(data=await run_service.create_run(payload))


@eval_router.get("/runs", response_model=BaseResponse[list[RunInfo]])
async def list_runs(
    dataset_id: int | None = Query(default=None, alias="datasetId"),
    status: str = Query(default=""),
    limit: int = Query(default=20, ge=1, le=200),
):
    return success(data=await run_service.list_runs(dataset_id, status, limit))


@eval_router.get("/runs/{run_id}", response_model=BaseResponse[RunDetailResponse])
async def get_run_detail(run_id: int):
    return success(data=await run_service.get_run_detail(run_id))


@eval_router.post("/runs/{run_id}/cancel", response_model=BaseResponse[CancelRunResponse])
async def cancel_run(run_id: int):
    return success(data=await run_service.cancel_run(run_id))


@eval_router.get("/runs/{run_id}/items/{case_id}", response_model=BaseResponse[RunItemDetailResponse])
async def get_run_item(run_id: int, case_id: int):
    return success(data=await run_service.get_run_item(run_id, case_id))


@eval_router.get("/runs/{run_id}/report/download")
async def download_report(run_id: int):
    """报告下载（Markdown 文件流，非 JSON，不包 BaseResponse）。"""
    md = await run_service.get_run_report_md(run_id)
    return PlainTextResponse(
        md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="eval_report_run{run_id}.md"'},
    )


# ============================================================= 对比


@eval_router.get("/runs/{run_id}/compare", response_model=BaseResponse[CompareResponse])
async def compare_runs(run_id: int, target: int | None = Query(default=None)):
    return success(data=await compare_service.compare_runs(run_id, target))


# ============================================================= 人工复核


@eval_router.get("/runs/{run_id}/review/pending", response_model=BaseResponse[list[PendingReviewItem]])
async def list_pending_reviews(run_id: int):
    return success(data=await review_service.list_pending_reviews(run_id))


@eval_router.post("/runs/{run_id}/items/{case_id}/review", response_model=BaseResponse[ReviewResultResponse])
async def review_item(run_id: int, case_id: int, payload: ReviewRequest):
    return success(data=await review_service.review_item(run_id, case_id, payload))
