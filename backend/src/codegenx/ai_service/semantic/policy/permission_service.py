"""编译期权限统一入口：一次 DB 会话解析全部参与表的行权限 + 列权限。

设计要点：
  - 权限权威来源 user_id 实时查 DB，不取 JWT 快照、不落 session_state；
  - 行权限逐表解析（base + 所有 JOIN 表），任一表都不能成为越权入口；
  - 列权限按用户当前业务角色 / 用户本人 / 全体取生效策略；
  - 合并权限版本进契约指纹，执行前重算比对（E_SEMANTIC_STALE）。

无 user_id（系统内部调用）时返回空解析，由上层记录提示；不凭空拒绝内部运维链路。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from codegenx.ai_service.semantic.policy import biz_role_repo, policy_repo
from codegenx.ai_service.semantic.policy.column_policy import (
    ColumnKey,
    ColumnPolicyResolution,
    column_key,
)
from codegenx.ai_service.semantic.policy.row_scope import (
    RowScope,
    RowScopePlan,
    _permission_version,
    _resolve_in_session,
)
from db.postgres.orm_session import session_scope


@dataclass(frozen=True)
class PermissionResolution:
    """一次编译所需的所有权限环境参数（显式传入编译器，不隐式取上下文）。"""

    row_scope: RowScopePlan = RowScopePlan()
    column_policy: ColumnPolicyResolution = ColumnPolicyResolution()
    permission_version: str = ""

    @property
    def needed(self) -> bool:
        return self.row_scope.needed or bool(self.column_policy.hidden or self.column_policy.masked)


def _split_table(ref: str) -> tuple[str, str]:
    text = str(ref or "").strip()
    schema, sep, table = text.partition(".")
    return (schema, table) if sep else ("", schema)


async def resolve_permissions(
    *, user_id: str, datasource_id: int, tables: list[str]
) -> PermissionResolution:
    """逐表解析行权限 + 列权限（只读；失败由行权限解析器 fail-closed 抛 PermissionScopeDeniedError）。"""
    if not user_id or not datasource_id:
        return PermissionResolution()

    scopes: list[RowScope] = []
    versions: list[object] = []
    required_tables: list[str] = []

    async with session_scope() as db:
        biz_role_ids = await biz_role_repo.list_biz_role_ids_by_user(db, user_id)
        role_versions = await biz_role_repo.biz_role_versions_by_user(db, user_id)
        versions.extend(role_versions)

        # 所有参与表（base + JOIN）逐表解析；重复表只解析一次，顺序稳定
        seen: set[str] = set()
        for ref in dict.fromkeys(tables):
            key = str(ref or "").strip()
            if not key or key in seen:
                continue
            seen.add(key)
            schema, table = _split_table(key)
            if not table:
                continue
            table_scopes, table_versions, required_key = await _resolve_in_session(
                db,
                user_id=user_id,
                datasource_id=datasource_id,
                schema=schema,
                table=table,
                biz_role_ids=biz_role_ids,
                role_versions=role_versions,
            )
            scopes.extend(table_scopes)
            versions.extend(table_versions)
            if required_key and required_key not in required_tables:
                required_tables.append(required_key)

        # 列权限：生效策略取 role（biz_role.id）/ user / all 三类主体
        hidden: set[ColumnKey] = set()
        masked: dict[ColumnKey, str] = {}
        rows = await policy_repo.list_effective_column_policies(db, datasource_id, biz_role_ids, user_id)
        for row in rows:
            policy = row.MetaColumnPolicy
            versions.append(policy.updated_at)
            key = column_key(row.schema_name or "", row.table_name or "", row.column_name or "")
            if str(policy.policy_type) == "hidden":
                hidden.add(key)
                masked.pop(key, None)
            elif key not in hidden:
                masked[key] = str(policy.mask_rule or "")

    version = _permission_version(*versions)
    return PermissionResolution(
        row_scope=RowScopePlan(
            scopes=tuple(scopes),
            permission_version=version,
            required_tables=tuple(required_tables),
        ),
        column_policy=ColumnPolicyResolution(
            hidden=frozenset(hidden), masked=masked, permission_version=version
        ),
        permission_version=version,
    )


def schema_whitelist(available_ds: Any, datasource: str) -> tuple[set[str], set[str]]:
    """编译期 schema 白名单判定（权限服务纯函数，无 I/O）。

    门禁 G7 调用本函数获取会话授权的数据源与 schema 集合，不再自行解析
    available_ds 字符串；判定结果用于当前数据源/参与表 schema 的授权校验。

    Returns:
        (allowed_datasources, allowed_schemas)：均为 lowercase；空集合表示该维度不限。
    """
    pairs: list[tuple[str, str]] = []
    for item in available_ds or ():
        text = str(item or "").strip()
        if not text:
            continue
        ds, _, schema = text.partition(".")
        pairs.append((ds.lower(), schema.lower()))
    if not pairs:
        return set(), set()
    allowed_ds = {ds for ds, _ in pairs}
    allowed_schemas = {schema for ds, schema in pairs if ds == datasource.lower() and schema}
    return allowed_ds, allowed_schemas
