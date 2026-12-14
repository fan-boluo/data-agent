"""权限配置出参：管理端列表行（前端驼峰）。"""

from __future__ import annotations

from datetime import datetime

from pydantic import Field

from shared.schema.common import CamelBaseModel


class BizRoleVO(CamelBaseModel):
    """业务角色列表行（含成员数）。"""

    id: int
    datasource_id: int = Field(alias="datasourceId")
    role_code: str = Field(alias="roleCode")
    role_name: str = Field(alias="roleName")
    schema_name: str = Field(default="", alias="schemaName")
    description: str
    enabled: bool
    member_count: int = Field(default=0, alias="memberCount")
    updated_at: datetime = Field(alias="updatedAt")


class RoleScopeVO(CamelBaseModel):
    """角色数据范围列表行。"""

    id: int
    subject_type: str = Field(alias="subjectType")
    subject_id: str = Field(alias="subjectId")
    datasource_id: int = Field(default=0, alias="datasourceId")
    scope_dim: str = Field(alias="scopeDim")
    scope_type: str = Field(alias="scopeType")
    scope_values: list[str] = Field(alias="scopeValues")
    enabled: bool
    updated_at: datetime = Field(alias="updatedAt")


class RowPolicyVO(CamelBaseModel):
    """行权限策略列表行。"""

    id: int
    datasource_id: int = Field(alias="datasourceId")
    schema_name: str = Field(alias="schemaName")
    table_name: str = Field(alias="tableName")
    scope_dim: str = Field(alias="scopeDim")
    scope_field: str = Field(alias="scopeField")
    scope_type: str = Field(alias="scopeType")
    required: bool
    enabled: bool
    updated_at: datetime = Field(alias="updatedAt")


class ColumnPolicyVO(CamelBaseModel):
    """列权限策略列表行（路径均由 join 得到）。"""

    id: int
    datasource_id: int = Field(alias="datasourceId")
    schema_name: str = Field(alias="schemaName")
    table_name: str = Field(alias="tableName")
    column_name: str = Field(alias="columnName")
    policy_type: str = Field(alias="policyType")
    mask_rule: str = Field(alias="maskRule")
    subject_type: str = Field(alias="subjectType")
    subject_id: str = Field(alias="subjectId")
    enabled: bool
    updated_at: datetime = Field(alias="updatedAt")
