"""role 子包 service：角色定义 / 角色成员用例 + 业务校验 + 事务边界。

权限：角色管理仅 admin 或 biz_db_admin 可执行；新增角色时 admin 仅可建「系统」类型、
biz_db_admin 仅可建「业务」类型，同时持有两者则可建两种。
成员来源：统一以 user_role 绑定表为准，admin/user 均落绑定表。
"""

from __future__ import annotations

import re

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from codegenx.gateway.middleware.jwt_auth import JWTUser
from codegenx.user_service.role import repository as role_repo
from codegenx.user_service.role.role_enum import RoleType, UserRole
from codegenx.user_service.role.vo import RoleMemberVO, RoleVO
from db.postgres.tables.platform import Role
from shared import log
from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode
from shared.exceptions.throw_utils import ThrowUtils

_ROLE_CODE_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


async def require_manager(db: AsyncSession, login_user: JWTUser) -> None:
    """角色管理守卫：平台管理员或业务库管理员之外的账号一律拒绝。"""
    if await role_repo.has_active_role_by_code(db, login_user.user_id, UserRole.ADMIN):
        return
    if await role_repo.has_active_role_by_code(db, login_user.user_id, UserRole.BIZ_DB_ADMIN):
        return
    ThrowUtils.throw(ErrorCode.NO_AUTH_ERROR, "仅管理员或业务库管理员可执行该操作")


async def active_role_codes(db: AsyncSession, user_id: str) -> list[str]:
    """用户持有的全部角色编码，供登录信息拼装。"""
    return await role_repo.list_role_codes_by_user(db, user_id)


async def grant_role(db: AsyncSession, user_id: str, role_code: str) -> None:
    """授予角色（调用方负责 commit），角色不存在时静默跳过。"""
    await role_repo.grant_role_by_code(db, user_id, role_code)


async def grant_project_admin(db: AsyncSession, user_id: str) -> None:
    """项目创建人授予全局「项目管理员」角色。

    由 app_service 创建项目用例在同一会话内调用，不自行 commit；
    命中已授予记录直接跳过，逻辑删除记录恢复为有效。
    """
    changed = await role_repo.grant_role_by_code(db, user_id, UserRole.PROJECT_ADMIN)
    if not changed:
        log.debug("role-service grant project_admin skipped userId={}", user_id)


async def list_role_vos(db: AsyncSession, login_user: JWTUser) -> list[RoleVO]:
    await require_manager(db, login_user)
    roles = await role_repo.list_roles(db)
    return [
        RoleVO(
            id=role.id,
            role_code=role.role_code,
            role_name=role.role_name,
            role_type=role.role_type,
            description=role.description,
            create_time=role.create_time,
        )
        for role in roles
    ]


async def list_member_vos(db: AsyncSession, login_user: JWTUser, role_code: str) -> list[RoleMemberVO]:
    await require_manager(db, login_user)
    role = await _get_role(db, role_code)
    users = await role_repo.list_members(db, role.id)
    return [
        RoleMemberVO(
            user_id=user.id,
            user_account=user.user_account,
            user_name=user.user_name,
        )
        for user in users
    ]


async def add_role(
    db: AsyncSession,
    login_user: JWTUser,
    role_code: str,
    role_name: str,
    role_type: str,
    description: str | None,
) -> int:
    await require_manager(db, login_user)
    code = role_code.strip()
    name = role_name.strip()
    ThrowUtils.throw_if(
        not _ROLE_CODE_PATTERN.match(code), ErrorCode.PARAMS_ERROR, "角色编码只能为小写字母、数字和下划线，且以字母开头"
    )
    ThrowUtils.throw_if(not name, ErrorCode.PARAMS_ERROR, "角色名称不能为空")
    ThrowUtils.throw_if(
        await role_repo.get_role_by_code(db, code) is not None, ErrorCode.PARAMS_ERROR, "角色编码已存在"
    )

    # 角色类型严格按权限放行：admin 建系统角色，业务库管理员建业务角色；其他角色不可新增
    is_admin = await role_repo.has_active_role_by_code(db, login_user.user_id, UserRole.ADMIN)
    is_biz_db_admin = await role_repo.has_active_role_by_code(db, login_user.user_id, UserRole.BIZ_DB_ADMIN)
    if not is_admin and not is_biz_db_admin:
        ThrowUtils.throw(ErrorCode.NO_AUTH_ERROR, "仅管理员或业务库管理员可新增角色")
    requested_type = next((item for item in RoleType if item.value == role_type), None)
    if requested_type is None:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "角色类型只能为「系统」或「业务」")
    if requested_type == RoleType.SYSTEM and not is_admin:
        ThrowUtils.throw(ErrorCode.NO_AUTH_ERROR, "仅管理员可新增系统类型角色")
    if requested_type == RoleType.BUSINESS and not is_biz_db_admin:
        ThrowUtils.throw(ErrorCode.NO_AUTH_ERROR, "仅业务库管理员可新增业务类型角色")

    role = role_repo.add_role(db, code, name, requested_type.value, description)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise BusinessException(ErrorCode.PARAMS_ERROR, "角色编码已存在") from exc
    await db.refresh(role)
    log.info("role-service add role roleCode={} operator={}", code, login_user.user_id)
    return role.id


async def add_member(db: AsyncSession, login_user: JWTUser, role_code: str, user_id: str) -> bool:
    await require_manager(db, login_user)
    role = await _get_role(db, role_code)
    ThrowUtils.throw_if(role.role_code == UserRole.USER, ErrorCode.PARAMS_ERROR, "普通用户角色无需添加成员")
    user = await role_repo.get_user_by_id(db, user_id)
    if user is None:
        raise BusinessException(ErrorCode.NOT_FOUND_ERROR, "用户不存在")

    await role_repo.grant_role_by_code(db, user_id, role.role_code)
    await db.commit()
    log.info("role-service add member roleCode={} userId={} operator={}", role.role_code, user_id, login_user.user_id)
    return True


async def remove_member(db: AsyncSession, login_user: JWTUser, role_code: str, user_id: str) -> bool:
    await require_manager(db, login_user)
    role = await _get_role(db, role_code)
    ThrowUtils.throw_if(role.role_code == UserRole.USER, ErrorCode.PARAMS_ERROR, "普通用户角色无法移除成员")

    binding = await role_repo.get_binding(db, user_id, role.id)
    if binding is None or binding.is_delete == 1:
        raise BusinessException(ErrorCode.NOT_FOUND_ERROR, "该用户不持有此角色")
    binding.is_delete = 1
    await db.commit()
    log.info(
        "role-service remove member roleCode={} userId={} operator={}", role.role_code, user_id, login_user.user_id
    )
    return True


async def set_members(db: AsyncSession, login_user: JWTUser, role_code: str, user_ids: list[str]) -> bool:
    """一次性设置角色成员：新增缺失绑定、移除多余绑定，统一在单事务提交。"""
    await require_manager(db, login_user)
    role = await _get_role(db, role_code)
    ThrowUtils.throw_if(role.role_code == UserRole.USER, ErrorCode.PARAMS_ERROR, "普通用户角色无需设置成员")

    target_ids = set(user_ids)
    if target_ids:
        found = await role_repo.list_members(db, role.id)
        found_ids = {user.id for user in found}
        for missing_id in target_ids - found_ids:
            user = await role_repo.get_user_by_id(db, missing_id)
            if user is None:
                raise BusinessException(ErrorCode.NOT_FOUND_ERROR, f"用户不存在：{missing_id}")
            # 复用被逻辑删除的绑定记录（恢复 is_delete），避免 uk_user_role 唯一键冲突
            await role_repo.grant_role_by_code(db, missing_id, role.role_code)
        for extra in found_ids - target_ids:
            binding = await role_repo.get_binding(db, extra, role.id)
            if binding is not None:
                binding.is_delete = 1
    else:
        for user in await role_repo.list_members(db, role.id):
            binding = await role_repo.get_binding(db, user.id, role.id)
            if binding is not None:
                binding.is_delete = 1

    await db.commit()
    log.info(
        "role-service set members roleCode={} count={} operator={}", role.role_code, len(target_ids), login_user.user_id
    )
    return True


async def _get_role(db: AsyncSession, role_code: str) -> Role:
    role = await role_repo.get_role_by_code(db, role_code)
    ThrowUtils.throw_if(role is None, ErrorCode.NOT_FOUND_ERROR, "角色不存在")
    return role  # type: ignore[return-value]
