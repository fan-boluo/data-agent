"""account 子模块 service：账号用例（注册/登录/CRUD/分页）+ 业务校验 + 事务边界。

数据访问下沉到 account.repository；VO 组装在本层；口令加密用域级 security_utils。
"""

from __future__ import annotations

from math import ceil

from sqlalchemy import Select
from sqlalchemy.ext.asyncio import AsyncSession

from codegenx.user_service.account import repository as user_repo
from codegenx.user_service.account.vo import LoginUserVO, UserVO
from codegenx.user_service.role import active_role_codes
from codegenx.user_service.role.role_enum import UserRole
from codegenx.user_service.security_utils import encrypt_password
from db.postgres.tables.platform import User
from shared.constants import DEFAULT_PAGE_NUM, DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode
from shared.schema.common import PageData


async def register(db: AsyncSession, user_account: str, user_password: str, check_password: str, user_name: str) -> str:
    _validate_register_params(user_account, user_password, check_password, user_name)
    if await user_repo.count_account(db, user_account) > 0:
        raise BusinessException(ErrorCode.PARAMS_ERROR, f"账号重复：{user_account}")

    user_id = await user_repo.generate_unique_id(db)
    user = user_repo.add(
        db, user_id, user_account, encrypt_password(user_password), user_name.strip(), UserRole.USER.value
    )
    await db.commit()
    await db.refresh(user)
    return user.id


async def login(db: AsyncSession, user_account: str, user_password: str):
    if not user_account or not user_password:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "参数为空")
    if len(user_account) < 4:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "账号长度过短")
    if len(user_password) < 8:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "密码长度过短")

    user = await user_repo.get_by_account(db, user_account, encrypt_password(user_password))
    if user is None:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "用户不存在或密码错误")
    return user


async def get_by_id(db: AsyncSession, user_id: str):
    return await user_repo.get_by_id(db, user_id)


async def get_login_vo(db: AsyncSession, user_id: str) -> LoginUserVO:
    """登录用户信息：账号字段 + 新角色编码（admin 仍走 user_role 旧字段）。"""
    user = await user_repo.get_by_id(db, user_id)
    if user is None:
        raise BusinessException(ErrorCode.NOT_FOUND_ERROR, "用户不存在")
    codes = await active_role_codes(db, user_id)
    return LoginUserVO(
        id=user.id,
        user_account=user.user_account,
        user_name=user.user_name,
        user_profile=user.user_profile,
        user_role=user.user_role,
        role_codes=codes,
        create_time=user.create_time,
        update_time=user.update_time,
    )


async def add_user(
    db: AsyncSession,
    user_account: str,
    user_password: str,
    user_name: str,
    user_profile: str | None,
    user_role: str | None,
) -> str:
    # 用户名必填：为空或全空白直接拒绝，不再回退默认"无名"
    if not user_name or not user_name.strip():
        raise BusinessException(ErrorCode.PARAMS_ERROR, "用户名为必填项")
    if await user_repo.count_account(db, user_account) > 0:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "账号重复")
    user_id = await user_repo.generate_unique_id(db)
    user = user_repo.add(
        db,
        user_id,
        user_account,
        encrypt_password(user_password),
        user_name.strip(),
        user_role or UserRole.USER.value,
        user_profile,
    )
    await db.commit()
    await db.refresh(user)
    return user.id


async def update_user(
    db: AsyncSession,
    user_id: str,
    user_name: str | None,
    user_profile: str | None,
    user_role: str | None,
) -> bool:
    user = await user_repo.get_by_id(db, user_id)
    if user is None:
        raise BusinessException(ErrorCode.NOT_FOUND_ERROR, "用户不存在")
    user.user_name = user_name
    user.user_profile = user_profile
    if user_role:
        user.user_role = user_role
    await db.commit()
    return True


async def delete_user(db: AsyncSession, user_id: str) -> bool:
    user = await user_repo.get_by_id(db, user_id)
    if user is None:
        raise BusinessException(ErrorCode.NOT_FOUND_ERROR, "用户不存在")
    user.is_delete = 1
    await db.commit()
    return True


async def list_user_vo_page(
    db: AsyncSession,
    page_num: int,
    page_size: int,
    user_id: str | None = None,
    user_account: str | None = None,
    user_name: str | None = None,
    user_profile: str | None = None,
    user_role: str | None = None,
    sort_field: str | None = None,
    sort_order: str | None = None,
) -> PageData[UserVO]:
    page_num = page_num if page_num > 0 else DEFAULT_PAGE_NUM
    page_size = page_size if page_size > 0 else DEFAULT_PAGE_SIZE
    page_size = min(page_size, MAX_PAGE_SIZE)
    stmt = _build_query(user_id, user_role, user_account, user_name, user_profile)
    stmt = _apply_sort(stmt, sort_field, sort_order)
    rows, count = await user_repo.page(db, stmt, page_num, page_size)
    return PageData[UserVO](
        records=[UserVO.model_validate(item) for item in rows],
        page_number=page_num,
        page_size=page_size,
        total_page=ceil(count / page_size) if count else 0,
        total_row=count,
        optimizeCountQuery=True,
    )


def _build_query(
    user_id: str | None,
    user_role: str | None,
    user_account: str | None,
    user_name: str | None,
    user_profile: str | None,
) -> Select:
    stmt = user_repo.base_query()
    if user_id is not None:
        stmt = stmt.where(User.id == user_id)
    if user_role:
        stmt = stmt.where(User.user_role == user_role)
    if user_account:
        stmt = stmt.where(User.user_account.like(f"%{user_account}%"))
    if user_name:
        stmt = stmt.where(User.user_name.like(f"%{user_name}%"))
    if user_profile:
        stmt = stmt.where(User.user_profile.like(f"%{user_profile}%"))
    return stmt


def _apply_sort(stmt: Select, sort_field: str | None, sort_order: str | None) -> Select:
    sort_map = {
        "id": User.id,
        "userAccount": User.user_account,
        "userName": User.user_name,
        "userProfile": User.user_profile,
        "userRole": User.user_role,
        "createTime": User.create_time,
        "updateTime": User.update_time,
    }
    order_field = sort_map.get(sort_field or "")
    if order_field is None:
        return stmt
    return stmt.order_by(order_field.asc() if sort_order == "ascend" else order_field.desc())


def _validate_register_params(user_account: str, user_password: str, check_password: str, user_name: str) -> None:
    if not user_account or not user_password or not check_password:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "参数为空")
    if not user_name or not user_name.strip():
        raise BusinessException(ErrorCode.PARAMS_ERROR, "用户名为必填项")
    if len(user_account) < 4:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "账号长度过短")
    if len(user_password) < 8 or len(check_password) < 8:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "密码长度过短")
    if user_password != check_password:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "两次输入的密码不一致")
    if len(user_name) > 20:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "用户名长度过长")
