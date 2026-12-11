"""权限配置用例：角色数据范围与行权限策略的管理端维护。

业务规则在本层（主体/范围类型合法、维度与字段非空、值集合为字符串数组），
PG 事务边界在本层（session_scope）；写操作返回 None，前端不消费返回值。
查询类只返回管理端列表，运行期解析走 metric_query.permission.row_scope。
"""

from __future__ import annotations

import re

from codegenx.ai_service.semantic.policy import policy_repo
from codegenx.ai_service.semantic.policy.policy_vo import BizRoleVO, ColumnPolicyVO, RoleScopeVO, RowPolicyVO
from db.postgres.orm_session import session_scope
from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode

_SUBJECT_TYPES = {"role", "user", "all"}
_SCOPE_TYPES = {"dept", "self", "custom"}
_BIZ_ROLE_CODE_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


# ── 业务角色 ────────────────────────────────────────────────────
async def list_biz_roles(datasource_id: int = 0, keyword: str = "") -> list[BizRoleVO]:
    async with session_scope() as db:
        rows = await policy_repo.list_biz_roles(db, datasource_id, keyword.strip())
        result: list[BizRoleVO] = []
        for r in rows:
            member_count = len(await policy_repo.list_biz_role_members(db, r.id))
            result.append(
                BizRoleVO(
                    id=r.id,
                    datasource_id=r.datasource_id,
                    role_code=r.role_code,
                    role_name=r.role_name,
                    description=r.description or "",
                    enabled=bool(r.enabled),
                    member_count=member_count,
                    updated_at=r.updated_at,
                )
            )
    return result


async def upsert_biz_role(
    datasource_id: int,
    role_code: str,
    role_name: str,
    description: str,
    enabled: bool,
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
        await policy_repo.upsert_biz_role(db, datasource_id, code, name, description.strip(), bool(enabled))


async def delete_biz_role(biz_role_id: int) -> None:
    if biz_role_id <= 0:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "业务角色 id 非法")
    async with session_scope() as db:
        await policy_repo.delete_biz_role(db, biz_role_id)


async def set_biz_role_members(biz_role_id: int, user_ids: list[str]) -> None:
    """一次性设置成员：新增缺失、移除多余，单事务提交。"""
    if biz_role_id <= 0:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "业务角色 id 非法")
    target = list(dict.fromkeys(uid.strip() for uid in user_ids if uid.strip()))
    async with session_scope() as db:
        role = await policy_repo.get_biz_role(db, biz_role_id)
        if role is None:
            raise BusinessException(ErrorCode.NOT_FOUND_ERROR, "业务角色不存在")
        for uid in target:
            if not await policy_repo.platform_user_exists(db, uid):
                raise BusinessException(ErrorCode.NOT_FOUND_ERROR, f"用户不存在：{uid}")
        current = set(await policy_repo.list_biz_role_members(db, biz_role_id))
        for uid in set(target) - current:
            await policy_repo.add_biz_role_member(db, biz_role_id, uid)
        for uid in current - set(target):
            await policy_repo.remove_biz_role_member(db, biz_role_id, uid)


def _check_subject(subject_type: str, subject_id: str) -> tuple[str, str]:
    subject_type = subject_type.strip()
    subject_id = subject_id.strip()
    if subject_type not in _SUBJECT_TYPES:
        raise BusinessException(ErrorCode.PARAMS_ERROR, f"主体类型非法: {subject_type}")
    if subject_type != "all" and not subject_id:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "主体标识不能为空")
    return subject_type, subject_id


def _check_dim(dim: str, label: str = "权限维度") -> str:
    dim = dim.strip()
    if not dim:
        raise BusinessException(ErrorCode.PARAMS_ERROR, f"{label}不能为空")
    return dim


def _check_scope_type(scope_type: str) -> str:
    scope_type = scope_type.strip()
    if scope_type not in _SCOPE_TYPES:
        raise BusinessException(ErrorCode.PARAMS_ERROR, f"范围类型非法: {scope_type}")
    return scope_type


# ── 角色数据范围 ────────────────────────────────────────────────
async def list_role_scopes(subject_type: str = "", keyword: str = "") -> list[RoleScopeVO]:
    async with session_scope() as db:
        rows = await policy_repo.list_role_scopes(db, subject_type.strip(), keyword.strip())
    return [
        RoleScopeVO(
            id=r.id,
            subject_type=r.subject_type,
            subject_id=r.subject_id,
            scope_dim=r.scope_dim,
            scope_type=r.scope_type,
            scope_values=[str(v) for v in (r.scope_values or [])],
            enabled=bool(r.enabled),
            updated_at=r.updated_at,
        )
        for r in rows
    ]


async def upsert_role_scope(
    subject_type: str,
    subject_id: str,
    scope_dim: str,
    scope_type: str,
    scope_values: list[str],
    enabled: bool,
) -> None:
    s_type, s_id = _check_subject(subject_type, subject_id)
    dim = _check_dim(scope_dim)
    s_scope = _check_scope_type(scope_type)
    values = [str(v).strip() for v in scope_values if str(v).strip()]
    if s_scope == "dept" and not values:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "dept 范围必须提供至少一个值")
    async with session_scope() as db:
        await policy_repo.upsert_role_scope(db, s_type, s_id, dim, s_scope, values, bool(enabled))


async def delete_role_scope(subject_type: str, subject_id: str, scope_dim: str) -> None:
    s_type, s_id = _check_subject(subject_type, subject_id)
    dim = _check_dim(scope_dim)
    async with session_scope() as db:
        await policy_repo.delete_role_scope(db, s_type, s_id, dim)


# ── 行权限策略 ──────────────────────────────────────────────────
async def list_row_policies(datasource_id: int = 0, schema: str = "") -> list[RowPolicyVO]:
    async with session_scope() as db:
        rows = await policy_repo.list_row_policies(db, datasource_id, schema.strip())
    return [
        RowPolicyVO(
            id=r.id,
            datasource_id=r.datasource_id,
            schema_name=r.schema_name,
            table_name=r.table_name,
            scope_dim=r.scope_dim,
            scope_field=r.scope_field,
            scope_type=r.scope_type,
            required=bool(r.required),
            enabled=bool(r.enabled),
            updated_at=r.updated_at,
        )
        for r in rows
    ]


async def upsert_row_policy(
    datasource_id: int,
    schema_name: str,
    table_name: str,
    scope_dim: str,
    scope_field: str,
    scope_type: str,
    required: bool,
    enabled: bool,
) -> None:
    if datasource_id <= 0:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "数据源 id 非法")
    table = _check_dim(table_name, "表名")
    dim = _check_dim(scope_dim)
    field = _check_dim(scope_field, "权限字段")
    s_scope = _check_scope_type(scope_type)
    async with session_scope() as db:
        await policy_repo.upsert_row_policy(
            db, datasource_id, schema_name.strip(), table, dim, field, s_scope, bool(required), bool(enabled)
        )


async def delete_row_policy(datasource_id: int, schema_name: str, table_name: str, scope_dim: str) -> None:
    if datasource_id <= 0:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "数据源 id 非法")
    table = _check_dim(table_name, "表名")
    dim = _check_dim(scope_dim)
    async with session_scope() as db:
        await policy_repo.delete_row_policy(db, datasource_id, schema_name.strip(), table, dim)


# ── 列权限策略 ────────────────────────────────────────────────
_POLICY_TYPES = {"hidden", "masked"}
_MASK_RULES = {"", "hash", "truncate", "null"}


async def list_column_policies(datasource_id: int = 0, schema: str = "") -> list[ColumnPolicyVO]:
    async with session_scope() as db:
        rows = await policy_repo.list_column_policies(db, datasource_id, schema.strip())
    return [
        ColumnPolicyVO(
            id=r.MetaColumnPolicy.id,
            datasource_id=int(r.datasource_id),
            schema_name=r.schema_name or "",
            table_name=r.table_name or "",
            column_name=r.column_name or "",
            policy_type=r.MetaColumnPolicy.policy_type,
            mask_rule=r.MetaColumnPolicy.mask_rule,
            subject_type=r.MetaColumnPolicy.subject_type,
            subject_id=r.MetaColumnPolicy.subject_id,
            enabled=bool(r.MetaColumnPolicy.enabled),
            updated_at=r.MetaColumnPolicy.updated_at,
        )
        for r in rows
    ]


async def upsert_column_policy(
    datasource_id: int,
    schema_name: str,
    table_name: str,
    column_name: str,
    policy_type: str,
    mask_rule: str,
    subject_type: str,
    subject_id: str,
    enabled: bool,
) -> None:
    if datasource_id <= 0:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "数据源 id 非法")
    ptype = policy_type.strip()
    rule = mask_rule.strip()
    s_type, s_id = _check_subject(subject_type, subject_id)
    table = _check_dim(table_name, "表名")
    col = _check_dim(column_name, "列名")
    if ptype not in _POLICY_TYPES:
        raise BusinessException(ErrorCode.PARAMS_ERROR, f"列策略类型非法: {ptype}")
    if rule not in _MASK_RULES:
        raise BusinessException(ErrorCode.PARAMS_ERROR, f"脱敏规则非法: {rule}")
    if ptype == "hidden":
        rule = ""
    elif not rule:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "masked 策略必须指定脱敏规则")
    async with session_scope() as db:
        column = await policy_repo.get_column_by_path(db, datasource_id, schema_name.strip(), table, col)
        if column is None:
            raise BusinessException(ErrorCode.NOT_FOUND_ERROR, f"列不存在: {schema_name}.{table}.{col}")
        await policy_repo.upsert_column_policy(db, int(column.id), ptype, rule, s_type, s_id, bool(enabled))


async def delete_column_policy(
    datasource_id: int, schema_name: str, table_name: str, column_name: str, subject_type: str, subject_id: str
) -> None:
    if datasource_id <= 0:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "数据源 id 非法")
    s_type, s_id = _check_subject(subject_type, subject_id)
    async with session_scope() as db:
        column = await policy_repo.get_column_by_path(
            db, datasource_id, schema_name.strip(), _check_dim(table_name, "表名"), _check_dim(column_name, "列名")
        )
        if column is None:
            raise BusinessException(ErrorCode.NOT_FOUND_ERROR, "列不存在")
        await policy_repo.delete_column_policy(db, int(column.id), s_type, s_id)
