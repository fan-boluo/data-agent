"""member 子模块 service：项目成员用例 + 业务校验（owner/admin 管理类操作）。"""

from __future__ import annotations

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from codegenx.app_service import access
from codegenx.app_service.app.service import get_existing_app
from codegenx.app_service.member import repository as member_repo
from codegenx.app_service.member.request import (
    AppMemberAddRequest,
    AppMemberBatchAddRequest,
    AppMemberBatchAddResult,
    AppMemberRemoveRequest,
)
from codegenx.app_service.member.vo import AppMemberVO
from codegenx.gateway.middleware.jwt_auth import JWTUser
from shared import log
from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode
from shared.exceptions.throw_utils import ThrowUtils


async def list_members(db: AsyncSession, app_id: str, login_user: JWTUser) -> list[AppMemberVO]:
    app = await get_existing_app(db, app_id)
    await access.require_participant(db, app, login_user)
    rows = await member_repo.list_with_user(db, app_id)
    return [
        AppMemberVO(
            appId=member.app_id,
            userId=member.user_id,
            userName=user.user_name if user else None,
            userAccount=user.user_account if user else None,
            createTime=member.create_time,
        )
        for member, user in rows
    ]


async def add_member(db: AsyncSession, request: AppMemberAddRequest, login_user: JWTUser) -> bool:
    app = await get_existing_app(db, request.app_id)
    await access.require_manager(db, app, login_user)
    # 邀请对象：优先按用户账号解析，否则按 userId
    if request.user_account and str(request.user_account).strip():
        target_user = await member_repo.get_user_by_account(db, str(request.user_account).strip())
    else:
        ThrowUtils.throw_if(not request.user_id, ErrorCode.PARAMS_ERROR, "请指定要邀请的用户")
        target_user = await member_repo.get_user(db, str(request.user_id))
    if target_user is None:
        raise BusinessException(ErrorCode.NOT_FOUND_ERROR, "用户不存在")
    member_user_id = target_user.id  # user_xxxx 前缀字符串
    ThrowUtils.throw_if(member_user_id == app.owner, ErrorCode.PARAMS_ERROR, "该用户已是项目属主")
    ThrowUtils.throw_if(
        await access.get_active_member(db, request.app_id, member_user_id) is not None,
        ErrorCode.PARAMS_ERROR,
        "该用户已是项目成员",
    )
    # 曾被移除的成员恢复原记录（唯一键 uk_app_user），否则新增
    existing = await member_repo.get_member(db, request.app_id, member_user_id)
    if existing is not None:
        existing.is_delete = 0
    else:
        member_repo.add(db, request.app_id, member_user_id)
    try:
        await db.commit()
    except IntegrityError as exc:
        # 并发重复添加命中唯一键：转业务错误而非 500
        await db.rollback()
        raise BusinessException(ErrorCode.PARAMS_ERROR, "该用户已是项目成员") from exc
    log.info(
        "app-service add member appId={} userId={} operator={}",
        request.app_id,
        member_user_id,
        login_user.user_id,
    )
    return True


async def add_members(
    db: AsyncSession, request: AppMemberBatchAddRequest, login_user: JWTUser
) -> AppMemberBatchAddResult:
    """批量添加成员：一次事务，跳过属主/已是成员/不存在的用户，恢复逻辑删除记录。"""
    app = await get_existing_app(db, request.app_id)
    await access.require_manager(db, app, login_user)
    # 去重、去空并保留选择顺序
    user_ids = list(dict.fromkeys(str(uid).strip() for uid in request.user_ids if str(uid).strip()))
    ThrowUtils.throw_if(not user_ids, ErrorCode.PARAMS_ERROR, "请选择要添加的成员")

    users = await member_repo.get_users_by_ids(db, user_ids)
    existing = await member_repo.get_members_by_ids(db, request.app_id, user_ids)

    added = 0
    skipped: list[str] = []
    for user_id in user_ids:
        if users.get(user_id) is None or user_id == app.owner:
            skipped.append(user_id)
            continue
        member = existing.get(user_id)
        if member is not None and member.is_delete == 0:
            skipped.append(user_id)
            continue
        if member is not None:
            member.is_delete = 0
        else:
            member_repo.add(db, request.app_id, user_id)
        added += 1

    try:
        await db.commit()
    except IntegrityError as exc:
        # 批量并发提交命中唯一键：转业务错误而非 500
        await db.rollback()
        raise BusinessException(ErrorCode.PARAMS_ERROR, "部分用户已是项目成员，请刷新后重试") from exc
    log.info(
        "app-service batch add members appId={} added={} skipped={} operator={}",
        request.app_id,
        added,
        len(skipped),
        login_user.user_id,
    )
    return AppMemberBatchAddResult(
        added_count=added,
        skipped_count=len(skipped),
        skipped_user_ids=skipped,
    )


async def remove_member(db: AsyncSession, request: AppMemberRemoveRequest, login_user: JWTUser) -> bool:
    app = await get_existing_app(db, request.app_id)
    await access.require_manager(db, app, login_user)
    member = await access.get_active_member(db, request.app_id, request.user_id)
    ThrowUtils.throw_if(member is None, ErrorCode.NOT_FOUND_ERROR, "该用户不是项目成员")
    # 逻辑删除：重新加入时恢复原记录
    member.is_delete = 1  # type: ignore[union-attr]
    await db.commit()
    log.info(
        "app-service remove member appId={} userId={} operator={}",
        request.app_id,
        request.user_id,
        login_user.user_id,
    )
    return True
