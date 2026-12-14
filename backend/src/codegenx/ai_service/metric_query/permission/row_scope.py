"""行级权限：user_id → 实时解析业务角色与数据范围 → RowScope。

设计（2026-12-11 A1 决策 + 0014/0018 迁移）：
  - **不把角色/scope 注入 session_state**。RuntimeSessionState 是纯调度态（跨 turn 长生命周期），
    权限会实时变化；编译期以 user_id 为锚实时查 DB，取当前生效角色与策略。
  - **数据角色来自 semantic.biz_role/biz_user_role，不再取 JWT.role_codes，也不取
    platform.user_role**。平台角色只管功能权限（登录/项目/管理端），JWT 里没有业务角色。
  - role_scope.subject_type='role' 时 subject_id 存 biz_role.id（文本）；角色改名不丢范围。
    0018 起 role_scope 带 datasource_id（0=全局兼容），user/all 主体按数据集隔离。
  - 权限版本 = 命中的 biz_role / biz_user_role / role_scope / meta_row_policy 的
    updated_at 最大值，进编译指纹；任一变更即改指纹，杜绝"改了范围还命中旧契约"。
  - fail-closed：meta_row_policy.required=true（该表必须注入行权限）但解析不到任何
    role_scope 范围 → 抛 E_PERMISSION_DENIED，拒绝编译，绝不退化成"不限制"。
  - 主体合并：用户当前持有的多个业务角色的范围取并集，再与用户本人 / 全体的范围合并；
    同一 scope_dim 多来源的值集合去重且顺序稳定（指纹可复现）。
  - self：scope_values 运行期填 [user_id]（user_id → 业务工号的映射尚未登记，见 TODO B3 余项）；
    custom：无值且 required 时 fail-closed，有值时按白名单保守处理（表达式规则未解析）。

跨域只读依赖：semantic.biz_role / biz_user_role / meta_row_policy / role_scope。
本模块不写库、不发业务事件。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from codegenx.ai_service.metric_query.constants import ErrorCode, QAError
from codegenx.ai_service.semantic.policy import biz_role_repo, policy_repo
from db.postgres.orm_session import session_scope


@dataclass(frozen=True)
class RowScope:
    """单个行权限维度：scope_field 限定在 scope_values（白名单）。"""

    scope_dim: str
    scope_type: str  # dept / self / custom
    scope_field: str
    scope_values: list[str] = field(default_factory=list)
    subject_type: str = ""  # role / user / all
    subject_id: str = ""
    schema: str = ""  # B3：物理表定位，多表 JOIN 逐表注入
    table: str = ""


@dataclass(frozen=True)
class RowScopeResolution:
    """一次行权限解析结果：所有生效维度 + 权限版本 + 强制注入表集合。

    scopes 为空表示该数据集无行权限策略（不注入）；调用方（B3 编译器）据此
    决定是否生成 row_scope Filter 节点。permission_version 必须进编译指纹。
    required_tables 记录 required=true 的策略表，供 T1 闸做覆盖检查（fail-closed）。
    """

    scopes: list[RowScope] = field(default_factory=list)
    permission_version: str = ""
    required_tables: tuple[str, ...] = ()


@dataclass(frozen=True)
class RowScopePlan:
    """多表行权限计划：编译入口在拿到 resolved.tables 后逐表解析合并。"""

    scopes: tuple[RowScope, ...] = ()
    permission_version: str = ""
    required_tables: tuple[str, ...] = ()

    @property
    def needed(self) -> bool:
        return bool(self.scopes or self.required_tables)


def _permission_version(*timestamps: object) -> str:
    """权限版本：取命中策略/范围/角色的最新 updated_at，稳定序列化进指纹。"""
    values = [str(t) for t in timestamps if t is not None and str(t)]
    return max(values) if values else ""


def _table_key(schema: str, table: str) -> str:
    return f"{schema}.{table}" if schema else table


async def _resolve_in_session(
    db: AsyncSession,
    *,
    user_id: str,
    datasource_id: int,
    schema: str,
    table: str,
    biz_role_ids: list[str],
    role_versions: list[object],
) -> tuple[list[RowScope], list[object], str]:
    """单表解析（共享 DB 会话），返回 (scopes, versions, required_table_key)。"""
    policies = await policy_repo.list_enabled_policies(db, datasource_id, schema, table)
    if not policies:
        return [], [], ""

    scopes: list[RowScope] = []
    versions: list[object] = []
    required_key = ""
    for policy in policies:
        versions.append(policy.updated_at)
        if getattr(policy, "required", False) and not required_key:
            required_key = _table_key(
                getattr(policy, "schema_name", "") or schema,
                getattr(policy, "table_name", "") or table,
            )
        if policy.scope_type == "self":
            scopes.append(
                RowScope(
                    scope_dim=policy.scope_dim,
                    scope_type="self",
                    scope_field=policy.scope_field,
                    scope_values=[user_id],
                    subject_type="user",
                    subject_id=user_id,
                    schema=getattr(policy, "schema_name", "") or schema,
                    table=getattr(policy, "table_name", "") or table,
                )
            )
            continue
        # 根据 policy 表的 scope_dim 列找 role_scope 表中的具体权限策略；0018 起按数据集隔离
        matches = await policy_repo.list_scope_values(
            db, biz_role_ids, user_id, policy.scope_dim, datasource_id
        )
        if not matches:
            if policy.required:
                raise QAError(
                    ErrorCode.E_PERMISSION_DENIED,
                    f"数据集 {table} 要求行权限（维度 {policy.scope_dim}），但当前用户无可用范围",
                    hint="请联系管理员为您的业务角色配置数据范围（语义层 biz_role scope）",
                    retryable=False,
                )
            continue

        # 多来源值并集去重（保持顺序稳定，指纹可复现）
        values: list[str] = []
        seen: set[str] = set()
        for row in matches:
            versions.append(row.updated_at)
            for raw in row.scope_values or []:
                value = str(raw)
                if value and value not in seen:
                    seen.add(value)
                    values.append(value)
        if not values and policy.required:
            raise QAError(
                ErrorCode.E_PERMISSION_DENIED,
                f"数据集 {table} 的行权限范围为空（维度 {policy.scope_dim}）",
                hint="required 策略不允许空值集合，请补充数据范围",
                retryable=False,
            )
        if not values:
            continue
        scopes.append(
            RowScope(
                scope_dim=policy.scope_dim,
                scope_type=policy.scope_type,
                scope_field=policy.scope_field,
                scope_values=values,
                subject_type="role",
                subject_id=",".join(biz_role_ids),
                schema=getattr(policy, "schema_name", "") or schema,
                table=getattr(policy, "table_name", "") or table,
            )
        )
    return scopes, versions, required_key


async def resolve_row_scope(
    *,
    user_id: str,
    datasource_id: int,
    schema: str = "",
    table: str = "",
) -> RowScopeResolution:
    """解析用户在指定表上的行级范围（实时查 DB，单表入口）。

    Args:
        user_id: 当前用户（权威来源 JWT → request.user_id，非会话缓存）
        datasource_id: 语义层 meta_datasource.id（调用方已 resolve_datasource）
        schema: schema 名（为空表示不限，库内唯一 schema 场景）
        table: 表名；为空时返回空解析（编译入口尚未定位到具体表）

    Returns:
        RowScopeResolution；无行权限策略时 scopes 为空。

    Raises:
        QAError(E_PERMISSION_DENIED): required 策略无范围命中（fail-closed）。
    """
    if not user_id or not table:
        return RowScopeResolution()

    async with session_scope() as db:
        biz_role_ids = await biz_role_repo.list_biz_role_ids_by_user(db, user_id)
        role_versions = await biz_role_repo.biz_role_versions_by_user(db, user_id)
        scopes, versions, required_key = await _resolve_in_session(
            db,
            user_id=user_id,
            datasource_id=datasource_id,
            schema=schema,
            table=table,
            biz_role_ids=biz_role_ids,
            role_versions=role_versions,
        )
        versions = [*role_versions, *versions]
        return RowScopeResolution(
            scopes=scopes,
            permission_version=_permission_version(*versions),
            required_tables=(required_key,) if required_key else (),
        )
