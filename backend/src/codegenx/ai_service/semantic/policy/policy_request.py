"""权限配置入参：角色数据范围与行权限策略（前端驼峰）。"""

from __future__ import annotations

from pydantic import Field

from shared.schema.common import CamelBaseModel


class BizRoleUpsertRequest(CamelBaseModel):
    """业务角色：同一数据源内按编码覆盖。"""

    datasource_id: int = Field(alias="datasourceId")
    role_code: str = Field(alias="roleCode")
    role_name: str = Field(alias="roleName")
    description: str = Field(default="")
    enabled: bool = True


class BizRoleMembersRequest(CamelBaseModel):
    """一次性设置业务角色成员。"""

    user_ids: list[str] = Field(default_factory=list, alias="userIds")


class RoleScopeUpsertRequest(CamelBaseModel):
    """角色/用户数据范围：主体 × 维度 → 值集合（同键覆盖）。"""

    subject_type: str = Field(default="role", alias="subjectType")
    subject_id: str = Field(default="", alias="subjectId")
    scope_dim: str = Field(alias="scopeDim")
    scope_type: str = Field(default="dept", alias="scopeType")
    scope_values: list[str] = Field(default_factory=list, alias="scopeValues")
    enabled: bool = True


class RowPolicyUpsertRequest(CamelBaseModel):
    """行权限策略：表 × 维度 → 物理字段 + 是否强制注入。"""

    datasource_id: int = Field(alias="datasourceId")
    schema_name: str = Field(default="", alias="schemaName")
    table_name: str = Field(alias="tableName")
    scope_dim: str = Field(alias="scopeDim")
    scope_field: str = Field(alias="scopeField")
    scope_type: str = Field(default="dept", alias="scopeType")
    required: bool = True
    enabled: bool = True


class ColumnPolicyUpsertRequest(CamelBaseModel):
    """列权限策略：按路径定位列 + 主体 + hidden/masked。"""

    datasource_id: int = Field(alias="datasourceId")
    schema_name: str = Field(default="", alias="schemaName")
    table_name: str = Field(alias="tableName")
    column_name: str = Field(alias="columnName")
    policy_type: str = Field(default="masked", alias="policyType")
    mask_rule: str = Field(default="hash", alias="maskRule")
    subject_type: str = Field(default="all", alias="subjectType")
    subject_id: str = Field(default="", alias="subjectId")
    enabled: bool = True
