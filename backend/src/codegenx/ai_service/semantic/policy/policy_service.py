"""权限配置用例：数据范围与行/列权限策略的管理端维护。

业务规则在本层（主体/范围类型合法、维度与字段非空、值集合为字符串数组），
PG 事务边界在本层（session_scope）；写操作返回 None，前端不消费返回值。
查询类只返回管理端列表，运行期解析走 semantic.policy.permission_service。
业务角色（biz_role / biz_user_role）用例已拆至 biz_role_service。
"""

from __future__ import annotations

from codegenx.ai_service.semantic.policy import policy_repo
from codegenx.ai_service.semantic.policy.policy_enum import (
    MASK_RULES,
    POLICY_TYPES,
    SCOPE_TYPES,
    SUBJECT_TYPES,
    MaskRule,
    PolicyType,
    ScopeType,
)
from codegenx.ai_service.semantic.policy.policy_vo import ColumnPolicyVO, RoleScopeVO, RowPolicyVO
from db.postgres.orm_session import session_scope
from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode


def _check_subject(subject_type: str, subject_id: str) -> tuple[str, str]:
    subject_type = subject_type.strip()
    subject_id = subject_id.strip()
    if subject_type not in SUBJECT_TYPES:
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
    if scope_type not in SCOPE_TYPES:
        raise BusinessException(ErrorCode.PARAMS_ERROR, f"范围类型非法: {scope_type}")
    return scope_type


# ── 角色数据范围 ────────────────────────────────────────────────
async def list_role_scopes(
    subject_type: str = "",
    keyword: str = "",
    datasource_id: int = 0,
    schema: str = "",
) -> list[RoleScopeVO]:
    async with session_scope() as db:
        rows = await policy_repo.list_role_scopes(
            db, subject_type.strip(), keyword.strip(), datasource_id, schema.strip()
        )
    return [
        RoleScopeVO(
            id=r.id,
            subject_type=r.subject_type,
            subject_id=r.subject_id,
            datasource_id=int(r.datasource_id or 0),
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
    datasource_id: int = 0,
) -> None:
    s_type, s_id = _check_subject(subject_type, subject_id)
    dim = _check_dim(scope_dim)
    s_scope = _check_scope_type(scope_type)
    values = [str(v).strip() for v in scope_values if str(v).strip()]
    if s_scope == ScopeType.DEPT and not values:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "dept 范围必须提供至少一个值")
    if int(datasource_id or 0) < 0:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "数据集 id 非法")
    async with session_scope() as db:
        await policy_repo.upsert_role_scope(
            db, s_type, s_id, dim, s_scope, values, bool(enabled), int(datasource_id or 0)
        )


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
        # 注册期强校验（设计 §4.1）：scope_field 必须是语义层已登记的物理列，
        # 否则编译期无法下推谓词；T1 闸只做运行期兜底，不能成为唯一防线。
        column = await policy_repo.get_column_by_path(db, datasource_id, schema_name.strip(), table, field)
        if column is None:
            raise BusinessException(
                ErrorCode.PARAMS_ERROR,
                f"权限字段未在语义层登记: {schema_name}.{table}.{field}（请先采集并确认该列）",
            )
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
    if ptype not in POLICY_TYPES:
        raise BusinessException(ErrorCode.PARAMS_ERROR, f"列策略类型非法: {ptype}")
    if rule not in MASK_RULES:
        raise BusinessException(ErrorCode.PARAMS_ERROR, f"脱敏规则非法: {rule}")
    if ptype == PolicyType.HIDDEN:
        rule = str(MaskRule.NONE)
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
