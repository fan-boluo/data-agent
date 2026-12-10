"""role 子包 service：角色定义 / 角色成员用例 + 业务校验 + 事务边界。

权限：角色管理仅 admin（沿用 user.user_role）或 biz_db_admin（绑定表）可执行。
成员来源：user/admin 走旧字段口径，其余角色走 user_role 绑定表（见 constants.py）。
"""

from __future__ import annotations

import re

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from codegenx.gateway.middleware.jwt_auth import JWTUser
from codegenx.user_service.role import repository as role_repo
from codegenx.user_service.role.role_enum import UserRole
from codegenx.user_service.role.vo import RoleMemberVO, RoleVO
from db.postgres.tables.platform import Role
from shared import log
from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode
from shared.exceptions.throw_utils import ThrowUtils

_ROLE_CODE_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


async def require_manager(db: AsyncSession, login_user: JWTUser) -> None:
    """角色管理守卫：平台管理员或业务库管理员之外的账号一律拒绝。"""
    if login_user.user_role == UserRole.ADMIN.value:
        return
    if await role_repo.has_active_role_by_code(db, login_user.user_id, UserRole.BIZ_DB_ADMIN):
        return
    ThrowUtils.throw(ErrorCode.NO_AUTH_ERROR, "仅管理员或业务库管理员可执行该操作")


async def active_role_codes(db: AsyncSession, user_id: str) -> list[str]:
    """用户持有的新角色编码（不含 user/admin 旧字段角色），供登录信息拼装。"""
    return await role_repo.list_role_codes_by_user(db, user_id)


async def grant_project_admin(db: AsyncSession, user_id: str) -> None:
    """项目创建人授予全局「项目管理员」角色。

    由 app_service 创建项目用例在同一会话内调用，不自行 commit；
    命中已授予记录直接跳过，逻辑删除记录恢复为有效。
    """
    role = await role_repo.get_role_by_code(db, UserRole.PROJECT_ADMIN)
    if role is None:
        log.warning("role-service grant project_admin missing builtin role userId={}", user_id)
        return
    binding = await role_repo.get_binding(db, user_id, role.id)
    if binding is None:
        role_repo.add_binding(db, user_id, role.id)
    elif binding.is_delete == 1:
        binding.is_delete = 0


async def list_role_vos(db: AsyncSession, login_user: JWTUser) -> list[RoleVO]:
    await require_manager(db, login_user)
    roles = await role_repo.list_roles(db)
    result: list[RoleVO] = []
    for role in roles:
        count = await role_repo.count_members(db, role.role_code, role.id)
        result.append(
            RoleVO(
                id=role.id,
                role_code=role.role_code,
                role_name=role.role_name,
                role_type=role.role_type,
                description=role.description,
                member_count=count,
                create_time=role.create_time,
            )
        )
    return result


async def list_member_vos(db: AsyncSession, login_user: JWTUser, role_code: str) -> list[RoleMemberVO]:
    await require_manager(db, login_user)
    role = await _get_role(db, role_code)
    users = await role_repo.list_members(db, role.role_code, role.id)
    return [
        RoleMemberVO(
            user_id=user.id,
            user_account=user.user_account,
            user_name=user.user_name,
            user_role=user.user_role,
        )
        for user in users
    ]


async def add_role(
    db: AsyncSession,
    login_user: JWTUser,
    role_code: str,
    role_name: str,
    description: str | None,
) -> str:
    await require_manager(db, login_user)
    code = role_code.strip()
    name = role_name.strip()
    ThrowUtils.throw_if(not _ROLE_CODE_PATTERN.match(code), ErrorCode.PARAMS_ERROR, "角色编码只能为小写字母、数字和下划线，且以字母开头")
    ThrowUtils.throw_if(not name, ErrorCode.PARAMS_ERROR, "角色名称不能为空")
    ThrowUtils.throw_if(await role_repo.get_role_by_code(db, code) is not None, ErrorCode.PARAMS_ERROR, "角色编码已存在")

    role_id = await role_repo.generate_unique_role_id(db)
    ThrowUtils.throw_if(not role_id, ErrorCode.SYSTEM_ERROR, "生成角色 ID 失败")
    role_repo.add_role(db, role_id, code, name, "business", description)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise BusinessException(ErrorCode.PARAMS_ERROR, "角色编码已存在") from exc
    log.info("role-service add role roleCode={} operator={}", code, login_user.user_id)
    return role_id


async def add_member(db: AsyncSession, login_user: JWTUser, role_code: str, user_id: str) -> bool:
    await require_manager(db, login_user)
    role = await _get_role(db, role_code)
    ThrowUtils.throw_if(role.role_code == UserRole.USER, ErrorCode.PARAMS_ERROR, "普通用户角色无需添加成员")
    user = await role_repo.get_user_by_id(db, user_id)
    if user is None:
        raise BusinessException(ErrorCode.NOT_FOUND_ERROR, "用户不存在")

    if role.role_code == UserRole.ADMIN:
        # admin 仍以 user.user_role 为准，保持 JWT / 前端守卫口径不变
        if user.user_role != UserRole.ADMIN:
            user.user_role = UserRole.ADMIN
    else:
        binding = await role_repo.get_binding(db, user_id, role.id)
        if binding is None:
            role_repo.add_binding(db, user_id, role.id)
        elif binding.is_delete == 1:
            binding.is_delete = 0
    await db.commit()
    log.info("role-service add member roleCode={} userId={} operator={}", role.role_code, user_id, login_user.user_id)
    return True


async def remove_member(db: AsyncSession, login_user: JWTUser, role_code: str, user_id: str) -> bool:
    await require_manager(db, login_user)
    role = await _get_role(db, role_code)
    ThrowUtils.throw_if(role.role_code == UserRole.USER, ErrorCode.PARAMS_ERROR, "普通用户角色无法移除成员")

    if role.role_code == UserRole.ADMIN:
        user = await role_repo.get_user_by_id(db, user_id)
        if user is None:
            raise BusinessException(ErrorCode.NOT_FOUND_ERROR, "用户不存在")
        if user.user_role == UserRole.ADMIN:
            user.user_role = UserRole.USER.value
    else:
        binding = await role_repo.get_binding(db, user_id, role.id)
        if binding is None or binding.is_delete == 1:
            raise BusinessException(ErrorCode.NOT_FOUND_ERROR, "该用户不持有此角色")
        binding.is_delete = 1
    await db.commit()
    log.info("role-service remove member roleCode={} userId={} operator={}", role.role_code, user_id, login_user.user_id)
    return True


async def _get_role(db: AsyncSession, role_code: str) -> Role:
    role = await role_repo.get_role_by_code(db, role_code)
    ThrowUtils.throw_if(role is None, ErrorCode.NOT_FOUND_ERROR, "角色不存在")
    return role  # type: ignore[return-value]
