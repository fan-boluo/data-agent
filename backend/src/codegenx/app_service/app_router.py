"""应用服务路由：应用 CRUD + 成员管理 + 数据集授权 + 代码文件管理 + 脚本执行。

本文件只做鉴权、Pydantic 入参、响应包装与业务异常兜底；业务规则与 VO 组装
在 app_service 各子包 service 层。路由集中在本模块，业务域内不再放路由文件。
"""

from __future__ import annotations

import shutil
from pathlib import Path as _Path

from fastapi import APIRouter, Body, Depends, File, Query, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask

from codegenx.app_service.app.request import (
    AppAddRequest,
    AppAdminUpdateRequest,
    AppQueryRequest,
    AppUpdateRequest,
)
from codegenx.app_service.app.service import AppService
from codegenx.app_service.app.vo import AppVO
from codegenx.app_service.dataset.request import AppDatasetsUpdateRequest
from codegenx.app_service.dataset.service import list_datasets, update_datasets
from codegenx.app_service.dataset.vo import AppDatasetVO
from codegenx.app_service.files import service as files_service
from codegenx.app_service.member import service as member_service
from codegenx.app_service.member.request import (
    AppMemberAddRequest,
    AppMemberBatchAddRequest,
    AppMemberBatchAddResult,
    AppMemberRemoveRequest,
)
from codegenx.app_service.member.vo import AppMemberVO
from codegenx.gateway.middleware.auth import JWTUser, require_login, require_role
from codegenx.user_service.role.role_enum import UserRole
from db.postgres.orm_session import get_db_session
from shared import log
from shared.constants import MAX_UPLOAD_FILE_SIZE
from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode
from shared.exceptions.throw_utils import ThrowUtils
from shared.schema.common import BaseResponse, DeleteRequest, PageData
from shared.utils.result_utils import success

router = APIRouter(prefix="/app", tags=["app"])


def _cleanup_temp_archive(zip_path: _Path) -> None:
    try:
        temp_dir = zip_path.parent
        if temp_dir.exists():
            shutil.rmtree(temp_dir, ignore_errors=True)
    except Exception:
        log.exception("cleanup temp archive failed")


def _system_error(exc: Exception) -> BusinessException:
    return BusinessException(ErrorCode.SYSTEM_ERROR, str(exc))


@router.post("/create", response_model=BaseResponse[str])
async def add_app(
    payload: AppAddRequest,
    http_request: Request,
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[str]:
    trace_id = getattr(http_request.state, "trace_id", None)
    log.info(
        "app-service add app request traceId={} userId={} appName={}",
        trace_id,
        current_user.user_id,
        payload.app_name,
    )
    try:
        app_id = await AppService(db).create_app(payload, current_user, trace_id=trace_id)
        log.info("app-service add app completed traceId={} userId={} appId={}", trace_id, current_user.user_id, app_id)
        return success(app_id)
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("add app failed traceId={} userId={}", trace_id, current_user.user_id)
        raise _system_error(exc) from exc


@router.delete("", response_model=BaseResponse[bool])
async def delete_app(
    app_id: str = Query(alias="appId"),
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[bool]:
    try:
        result = await AppService(db).delete_app(app_id, current_user)
        return success(result)
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("delete app failed")
        raise _system_error(exc) from exc


@router.get("/{app_id}", response_model=BaseResponse[dict | None])
async def get_app(
    app_id: str,
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[dict | None]:
    try:
        result = await AppService(db).get_app_vo_by_id(app_id, current_user)
        return success(result.model_dump(by_alias=True) if result is not None else None)
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("get app failed")
        raise _system_error(exc) from exc


@router.get("/get/vo", response_model=BaseResponse[AppVO])
async def get_app_vo(
    id: str = Query(),
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[AppVO]:
    try:
        return success(await AppService(db).get_app_vo_by_id(id, current_user))
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("get app vo failed")
        raise _system_error(exc) from exc


@router.post("/update", response_model=BaseResponse[bool])
async def update_app(
    request: AppUpdateRequest,
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[bool]:
    try:
        return success(await AppService(db).update_app(request, current_user))
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("update app failed")
        raise _system_error(exc) from exc


@router.post("/admin/update", response_model=BaseResponse[bool])
async def admin_update_app(
    request: AppAdminUpdateRequest,
    current_user: JWTUser = Depends(require_role(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[bool]:
    try:
        return success(await AppService(db).admin_update_app(request, current_user))
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("admin update app failed")
        raise _system_error(exc) from exc


@router.post("/delete", response_model=BaseResponse[bool])
async def delete_app_post(
    request: DeleteRequest,
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[bool]:
    try:
        return success(await AppService(db).delete_app(request.id, current_user))
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("delete app post failed")
        raise _system_error(exc) from exc


@router.post("/admin/delete", response_model=BaseResponse[bool])
async def admin_delete_app(
    request: DeleteRequest,
    current_user: JWTUser = Depends(require_role(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[bool]:
    try:
        return success(await AppService(db).delete_app_by_admin(request.id, current_user))
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("admin delete app failed")
        raise _system_error(exc) from exc


@router.post("/my/list/page/vo", response_model=BaseResponse[PageData[AppVO]])
async def list_my_apps(
    request: AppQueryRequest,
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[PageData[AppVO]]:
    try:
        return success(await AppService(db).list_my_app_vo_by_page(request, current_user))
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("list my apps failed")
        raise _system_error(exc) from exc


@router.post("/admin/list/page/vo", response_model=BaseResponse[PageData[AppVO]])
async def list_all_apps_for_admin(
    request: AppQueryRequest,
    current_user: JWTUser = Depends(require_role(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[PageData[AppVO]]:
    try:
        return success(await AppService(db).list_all_app_vo_by_page(request, current_user))
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("admin list apps failed")
        raise _system_error(exc) from exc


# ---------------------- 项目业务库授权 ----------------------


@router.get("/datasets/{app_id}", response_model=BaseResponse[list[AppDatasetVO]])
async def list_app_datasets(
    app_id: str,
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[list[AppDatasetVO]]:
    """项目可访问的业务库授权列表（参与成员可见）。"""
    try:
        return success(await list_datasets(db, app_id, current_user))
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("list app datasets failed appId={}", app_id)
        raise _system_error(exc) from exc


@router.post("/datasets/update", response_model=BaseResponse[list[AppDatasetVO]])
async def update_app_datasets(
    request: AppDatasetsUpdateRequest,
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[list[AppDatasetVO]]:
    """覆盖式更新项目业务库授权（仅 owner/admin）。"""
    try:
        return success(await update_datasets(db, request.app_id, request.datasets, current_user))
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("update app datasets failed appId={}", request.app_id)
        raise _system_error(exc) from exc


# ---------------------- 项目成员管理 ----------------------


@router.get("/member/list/{app_id}", response_model=BaseResponse[list[AppMemberVO]])
async def list_app_members(
    app_id: str,
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[list[AppMemberVO]]:
    try:
        return success(await member_service.list_members(db, app_id, current_user))
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("list app members failed appId={}", app_id)
        raise _system_error(exc) from exc


@router.post("/member/add", response_model=BaseResponse[bool])
async def add_app_member(
    request: AppMemberAddRequest,
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[bool]:
    try:
        return success(await member_service.add_member(db, request, current_user))
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("add app member failed appId={} account={}", request.app_id, request.user_account)
        raise _system_error(exc) from exc


@router.post("/member/addBatch", response_model=BaseResponse[AppMemberBatchAddResult])
async def add_app_members(
    request: AppMemberBatchAddRequest,
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[AppMemberBatchAddResult]:
    try:
        return success(await member_service.add_members(db, request, current_user))
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("batch add app members failed appId={}", request.app_id)
        raise _system_error(exc) from exc


@router.post("/member/remove", response_model=BaseResponse[bool])
async def remove_app_member(
    request: AppMemberRemoveRequest,
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[bool]:
    try:
        return success(await member_service.remove_member(db, request, current_user))
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("remove app member failed appId={} userId={}", request.app_id, request.user_id)
        raise _system_error(exc) from exc


# ---------------------- 文件管理（成员各自目录隔离） ----------------------


@router.get("/download/{app_id}")
async def download_app_code(
    app_id: str,
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
):
    try:
        zip_path = await files_service.download_app_code(db, app_id, current_user)
        background = BackgroundTask(_cleanup_temp_archive, zip_path)
        return FileResponse(
            path=str(zip_path), filename=f"{app_id}.zip", media_type="application/zip", background=background
        )
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("download app code failed")
        raise _system_error(exc) from exc


@router.get("/code/tree/{app_id}", response_model=BaseResponse[list])
async def get_app_code_tree(
    app_id: str,
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[list]:
    try:
        return success(await files_service.get_code_tree(db, app_id, current_user))
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("get app code tree failed appId={}", app_id)
        raise _system_error(exc) from exc


@router.get("/code/file/{app_id}", response_model=BaseResponse[str])
async def get_app_code_file(
    app_id: str,
    path: str = Query(...),
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[str]:
    try:
        return success(await files_service.get_code_file(db, app_id, path, current_user))
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("get app code file failed appId={} path={}", app_id, path)
        raise _system_error(exc) from exc


@router.get("/code/file/download/{app_id}")
async def download_app_code_file(
    app_id: str,
    path: str = Query(...),
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
):
    try:
        file_path = await files_service.download_code_file(db, app_id, path, current_user)
        return FileResponse(path=str(file_path), filename=file_path.name, media_type="application/octet-stream")
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("download app code file failed appId={} path={}", app_id, path)
        raise _system_error(exc) from exc


@router.post("/code/file/{app_id}", response_model=BaseResponse[bool])
async def save_app_code_file(
    app_id: str,
    path: str = Query(...),
    payload: dict[str, object] = Body(...),
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[bool]:
    try:
        content = str(payload.get("content", "") or "")
        return success(await files_service.save_code_file(db, app_id, path, content, current_user))
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("save app code file failed appId={} path={}", app_id, path)
        raise _system_error(exc) from exc


@router.post("/code/file/create/{app_id}", response_model=BaseResponse[bool])
async def create_app_code_file(
    app_id: str,
    path: str = Query(...),
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[bool]:
    try:
        return success(await files_service.create_file(db, app_id, path, current_user))
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("create app code file failed appId={} path={}", app_id, path)
        raise _system_error(exc) from exc


@router.post("/code/folder/create/{app_id}", response_model=BaseResponse[bool])
async def create_app_code_folder(
    app_id: str,
    path: str = Query(...),
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[bool]:
    try:
        return success(await files_service.create_folder(db, app_id, path, current_user))
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("create app code folder failed appId={} path={}", app_id, path)
        raise _system_error(exc) from exc


@router.post("/code/file/upload/{app_id}", response_model=BaseResponse[bool])
async def upload_app_code_file(
    app_id: str,
    path: str = Query(...),
    file: UploadFile = File(...),
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[bool]:
    try:
        if file.size is not None and file.size > MAX_UPLOAD_FILE_SIZE:
            ThrowUtils.throw_if(True, ErrorCode.PARAMS_ERROR, "上传文件超过20MB，请缩减后重试")
        content = await file.read()
        return success(await files_service.upload_file(db, app_id, path, content, current_user))
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("upload app code file failed appId={} path={}", app_id, path)
        raise _system_error(exc) from exc


@router.delete("/code/{app_id}", response_model=BaseResponse[bool])
async def delete_app_code_node(
    app_id: str,
    path: str = Query(...),
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[bool]:
    try:
        return success(await files_service.delete_node(db, app_id, path, current_user))
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("delete app code node failed appId={} path={}", app_id, path)
        raise _system_error(exc) from exc


@router.post("/code/rename/{app_id}", response_model=BaseResponse[bool])
async def rename_app_code_node(
    app_id: str,
    from_param: str = Query(..., alias="from"),
    to: str = Query(...),
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[bool]:
    try:
        return success(await files_service.rename_node(db, app_id, from_param, to, current_user))
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("rename app code node failed appId={} from={} to={}", app_id, from_param, to)
        raise _system_error(exc) from exc


@router.post("/code/run/{app_id}")
async def run_app_code_script(
    app_id: str,
    payload: dict[str, object] = Body(...),
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
):
    try:
        file_path = str(payload.get("path", "") or "")
        env = str(payload.get("env", "model") or "model")
        return StreamingResponse(
            files_service.run_script(db, app_id, file_path, env, current_user),
            media_type="text/event-stream",
        )
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("run app code script failed appId={} path={}", app_id, payload.get("path", ""))
        raise _system_error(exc) from exc


@router.get("/db/tables/{app_id}", response_model=BaseResponse[list])
async def get_app_db_tables(
    app_id: str,
    current_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
) -> BaseResponse[list]:
    try:
        return success(await files_service.get_db_tables(db, app_id, current_user))
    except BusinessException:
        raise
    except Exception as exc:
        log.exception("get app db tables failed appId={}", app_id)
        raise _system_error(exc) from exc
