"""业务角色用例：biz_role 与成员维护（管理端）。

业务规则（编码格式、成员存在性）在本层，PG 事务边界在本层（session_scope）；
数据访问全部走 biz_role_repo，与 policy_service（数据范围/行列策略）职责分离。
"""

from __future__ import annotations

import re

from codegenx.ai_service.semantic.policy import biz_role_repo
from codegenx.ai_service.semantic.policy.policy_vo import BizRoleVO
from db.postgres.orm_session import session_scope
from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode

_BIZ_ROLE_CODE_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


async def list_biz_roles(
    datasource_id: int = 0, keyword: str = "", schema_name: str = ""
) -> list[BizRoleVO]:
    async with session_scope() as db:
        rows = await biz_role_repo.list_biz_roles(db, datasource_id, keyword.strip(), schema_name=schema_name.strip())
        result: list[BizRoleVO] = []
        for r in rows:
            member_count = len(await biz_role_repo.list_biz_role_members(db, r.id))
            result.append(
                BizRoleVO(
                    id=r.id,
                    datasource_id=r.datasource_id,
                    role_code=r.role_code,
                    role_name=r.role_name,
                    schema_name=r.schema_name or "",
                    description=r.description or "",
                    enabled=bool(r.enabled),
                    member_count=member_count,
                    updated_at=r.updated_at,
                )
            )
    return result


async def list_biz_role_members(biz_role_id: int) -> list[str]:
    """业务角色当前成员（user_id 列表），供管理端「设置用户」回填。"""
    if biz_role_id <= 0:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "业务角色 id 非法")
    async with session_scope() as db:
        return await biz_role_repo.list_biz_role_members(db, biz_role_id)


async def upsert_biz_role(
    datasource_id: int,
    role_code: str,
    role_name: str,
    description: str,
    enabled: bool,
    schema_name: str = "",
) -> None:
    if datasource_id <= 0:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "数据源 id 非法")
    code = role_code.strip()
    name = role_name.strip()
    if not _BIZ_ROLE_CODE_PATTERN.match(code):
        raise BusinessException(ErrorCode.PARAMS_ERROR, "角色编码只能为小写字母、数字和下划线，且以字母开头")
    if not name:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "角色名称不能为空")
    async with session_scope() as db:
        await biz_role_repo.upsert_biz_role(
            db, datasource_id, code, name, description.strip(), bool(enabled), schema_name.strip()
        )


async def delete_biz_role(biz_role_id: int) -> None:
    if biz_role_id <= 0:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "业务角色 id 非法")
    async with session_scope() as db:
        await biz_role_repo.delete_biz_role(db, biz_role_id)


async def set_biz_role_members(biz_role_id: int, user_ids: list[str]) -> None:
    """一次性设置成员：新增缺失、移除多余，单事务提交。"""
    if biz_role_id <= 0:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "业务角色 id 非法")
    target = list(dict.fromkeys(uid.strip() for uid in user_ids if uid.strip()))
    async with session_scope() as db:
        role = await biz_role_repo.get_biz_role(db, biz_role_id)
        if role is None:
            raise BusinessException(ErrorCode.NOT_FOUND_ERROR, "业务角色不存在")
        for uid in target:
            if not await biz_role_repo.platform_user_exists(db, uid):
                raise BusinessException(ErrorCode.NOT_FOUND_ERROR, f"用户不存在：{uid}")
        current = set(await biz_role_repo.list_biz_role_members(db, biz_role_id))
        for uid in set(target) - current:
            await biz_role_repo.add_biz_role_member(db, biz_role_id, uid)
        for uid in current - set(target):
            await biz_role_repo.remove_biz_role_member(db, biz_role_id, uid)
