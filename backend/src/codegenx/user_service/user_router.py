"""用户服务路由：登录 JWT 签发 / 登出 / 用户 CRUD。

本文件只做鉴权、入参包装与响应包装；业务规则在 user_service.account.service。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel

from codegenx.gateway.middleware.auth import login_and_create_token, require_login
from codegenx.gateway.middleware.jwt_auth import JWTAuth, JWTUser
from codegenx.gateway.services.jwt_revocation_service import get_revocation_service
from codegenx.user_service import account
from codegenx.user_service.account.request import (
    UserAddRequest,
    UserLoginRequest,
    UserQueryRequest,
    UserRegisterRequest,
    UserUpdateRequest,
)
from codegenx.user_service.account.vo import LoginUserVO, UserVO
from db.postgres.orm_session import get_db_session
from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode
from shared.schema.common import BaseResponse, DeleteRequest, PageData
from shared.utils.result_utils import success

router = APIRouter(prefix="/user", tags=["user"])


class LogoutAllRequest(BaseModel):
    """Request to revoke all user tokens across all devices."""

    revoke_all: bool = False


@router.post("/login", response_model=BaseResponse[str])
async def user_login(
    payload: UserLoginRequest,
    response: Response,
    db=Depends(get_db_session),
) -> BaseResponse[str]:
    user = await account.login(db, payload.user_account, payload.user_password)
    token = await login_and_create_token(response, user)
    return success(token)


@router.post("/register", response_model=BaseResponse[str])
async def user_register(
    payload: UserRegisterRequest,
    db=Depends(get_db_session),
) -> BaseResponse[str]:
    user_id = await account.register(
        db,
        payload.user_account,
        payload.user_password,
        payload.check_password,
        payload.user_name,
    )
    return success(str(user_id))


@router.post("/logout", response_model=BaseResponse[bool])
async def user_logout(
    request: Request,
    body: LogoutAllRequest = LogoutAllRequest(),
    jwt_user: JWTUser = Depends(require_login),
) -> BaseResponse[bool]:
    """Logout — revoke current token. Set revoke_all=true to revoke all device tokens."""
    token = JWTAuth.extract_token_from_request(request)
    if token is None:
        raise BusinessException(ErrorCode.NOT_LOGIN_ERROR, "未登录")

    revoke_svc = await get_revocation_service()

    if body.revoke_all:
        # Mass revocation: bump token_version, invalidating ALL user tokens
        await revoke_svc.revoke_all_user_tokens(jwt_user.user_id)
    else:
        # Single token revocation
        await revoke_svc.revoke_token(jwt_user.user_id, token)

    return success(True)


@router.get("/get/login", response_model=BaseResponse[LoginUserVO])
async def get_login(
    jwt_user: JWTUser = Depends(require_login),
    db=Depends(get_db_session),
) -> BaseResponse[LoginUserVO]:
    user = await account.get_by_id(db, jwt_user.user_id)
    if user is None:
        raise BusinessException(ErrorCode.NOT_FOUND_ERROR, "用户不存在")
    return success(LoginUserVO.model_validate(user))


@router.get("/get", response_model=BaseResponse[UserVO])
async def get_user_by_id(
    id: str = Query(...),
    jwt_user: JWTUser = Depends(require_login),
    db=Depends(get_db_session),
) -> BaseResponse[UserVO]:
    user = await account.get_by_id(db, id)
    if user is None:
        raise BusinessException(ErrorCode.NOT_FOUND_ERROR, "用户不存在")
    return success(UserVO.model_validate(user))


@router.get("/get/vo", response_model=BaseResponse[UserVO])
async def get_user_vo_by_id(
    id: str = Query(...),
    jwt_user: JWTUser = Depends(require_login),
    db=Depends(get_db_session),
) -> BaseResponse[UserVO]:
    user = await account.get_by_id(db, id)
    if user is None:
        raise BusinessException(ErrorCode.NOT_FOUND_ERROR, "用户不存在")
    return success(UserVO.model_validate(user))


@router.post("/add", response_model=BaseResponse[str])
async def add_user(
    payload: UserAddRequest,
    jwt_user: JWTUser = Depends(require_login),
    db=Depends(get_db_session),
) -> BaseResponse[str]:
    user_id = await account.add_user(
        db,
        payload.user_account,
        payload.user_password or "",
        payload.user_name,
        payload.user_profile,
        payload.user_role,
    )
    return success(str(user_id))


@router.post("/update", response_model=BaseResponse[bool])
async def update_user(
    payload: UserUpdateRequest,
    jwt_user: JWTUser = Depends(require_login),
    db=Depends(get_db_session),
) -> BaseResponse[bool]:
    ok = await account.update_user(
        db,
        payload.id,
        payload.user_name,
        payload.user_profile,
        payload.user_role,
    )
    return success(ok)


@router.post("/delete", response_model=BaseResponse[bool])
async def delete_user(
    payload: DeleteRequest,
    jwt_user: JWTUser = Depends(require_login),
    db=Depends(get_db_session),
) -> BaseResponse[bool]:
    ok = await account.delete_user(db, payload.id)
    return success(ok)


@router.post("/list/page/vo", response_model=BaseResponse[PageData[UserVO]])
async def list_user_vo_page(
    payload: UserQueryRequest,
    jwt_user: JWTUser = Depends(require_login),
    db=Depends(get_db_session),
) -> BaseResponse[PageData[UserVO]]:
    return success(
        await account.list_user_vo_page(
            db,
            payload.page_num,
            payload.page_size,
            user_id=payload.id,
            user_account=payload.user_account,
            user_name=payload.user_name,
            user_profile=payload.user_profile,
            user_role=payload.user_role,
            sort_field=payload.sort_field,
            sort_order=payload.sort_order,
        )
    )
