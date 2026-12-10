"""角色管理路由：角色列表 / 成员列表 / 新增角色 / 角色成员设置。

本文件只做鉴权、入参包装与响应包装；业务规则在 user_service.role.service。
权限由 service 层的 require_manager 守卫判定（admin 或 biz_db_admin）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from codegenx.gateway.middleware.auth import require_login
from codegenx.gateway.middleware.jwt_auth import JWTUser
from codegenx.user_service import role
from codegenx.user_service.role.request import RoleAddRequest, RoleMemberRequest, RoleMembersSetRequest
from codegenx.user_service.role.vo import RoleMemberVO, RoleVO
from db.postgres.orm_session import get_db_session
from shared.schema.common import BaseResponse
from shared.utils.result_utils import success

router = APIRouter(prefix="/role", tags=["role"])


@router.get("/list", response_model=BaseResponse[list[RoleVO]])
async def list_roles(
    jwt_user: JWTUser = Depends(require_login),
    db=Depends(get_db_session),
) -> BaseResponse[list[RoleVO]]:
    return success(await role.list_role_vos(db, jwt_user))


@router.get("/members", response_model=BaseResponse[list[RoleMemberVO]])
async def list_members(
    role_code: str = Query(..., alias="roleCode"),
    jwt_user: JWTUser = Depends(require_login),
    db=Depends(get_db_session),
) -> BaseResponse[list[RoleMemberVO]]:
    return success(await role.list_member_vos(db, jwt_user, role_code))


@router.post("/add", response_model=BaseResponse[int])
async def add_role(
    payload: RoleAddRequest,
    jwt_user: JWTUser = Depends(require_login),
    db=Depends(get_db_session),
) -> BaseResponse[int]:
    return success(
        await role.add_role(
            db,
            jwt_user,
            payload.role_code,
            payload.role_name,
            payload.role_type,
            payload.description,
        )
    )


@router.post("/member/add", response_model=BaseResponse[bool])
async def add_member(
    payload: RoleMemberRequest,
    jwt_user: JWTUser = Depends(require_login),
    db=Depends(get_db_session),
) -> BaseResponse[bool]:
    return success(await role.add_member(db, jwt_user, payload.role_code, payload.user_id))


@router.post("/member/remove", response_model=BaseResponse[bool])
async def remove_member(
    payload: RoleMemberRequest,
    jwt_user: JWTUser = Depends(require_login),
    db=Depends(get_db_session),
) -> BaseResponse[bool]:
    return success(await role.remove_member(db, jwt_user, payload.role_code, payload.user_id))


@router.post("/members/set", response_model=BaseResponse[bool])
async def set_members(
    payload: RoleMembersSetRequest,
    jwt_user: JWTUser = Depends(require_login),
    db=Depends(get_db_session),
) -> BaseResponse[bool]:
    return success(await role.set_members(db, jwt_user, payload.role_code, payload.user_ids))
