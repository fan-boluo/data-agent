"""agent schema 表结构声明（平台资源与项目授权）。

6 张表：
  - agent.tool / agent.skill：平台资源，is_platform_enabled 为全局总开关（紧急熔断）
  - agent.app_tool / agent.app_skill：按 app 的授权记录（开关 + 覆写配置）
  - agent.skill_tool_rel：skill ↔ tool 多对多关联（只读展示）
  - agent.agent：平台智能体手动总开关（LLM 可用性由 agent/runtime.py 实时计算）

表结构真源：init/params_schema.sql
约定：本文件是 agent schema 唯一声明处，alembic 与各业务域 ORM 共用这一份 metadata。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from shared.models.orm_utils import jsonb_default, now_default, tstz_column


class AgentBase(DeclarativeBase):
    """agent schema ORM 基类。"""

    metadata = sa.MetaData(schema="agent")


metadata = AgentBase.metadata


# ------------------------------------------------------------
# agent.tool：平台工具
# ------------------------------------------------------------
class Tool(AgentBase):
    """平台工具：全局总开关 is_platform_enabled，参数 default_config。"""

    __tablename__ = "tool"
    __table_args__ = (
        sa.UniqueConstraint("tool_code", name="tool_tool_code_key"),
        {"comment": "平台工具：全局总开关 is_platform_enabled，参数 default_config"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True, comment="自增主键")
    tool_code: Mapped[str] = mapped_column(sa.String(64), nullable=False, comment="程序内部唯一编码，硬编码依赖这个")
    tool_name: Mapped[str] = mapped_column(sa.String(128), nullable=False, comment="后台展示名称，可修改")
    description: Mapped[str | None] = mapped_column(sa.Text, comment="面向使用者的功能介绍")
    # JSONB 列注解统一用 Any，避免运行期无关的类型争议
    default_config: Mapped[Any] = mapped_column(
        JSONB, nullable=False, server_default=jsonb_default(), comment="默认参数配置"
    )
    is_platform_enabled: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default=sa.text("true"), comment="平台全局总开关"
    )
    remark: Mapped[str | None] = mapped_column(sa.Text, comment="管理员内部备注、风险说明")
    operator_id: Mapped[str | None] = mapped_column(sa.String(32), comment="最后操作人 user id")
    created_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="创建时间"
    )
    updated_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="更新时间"
    )


# ------------------------------------------------------------
# agent.app_tool：项目工具授权
# ------------------------------------------------------------
class AppTool(AgentBase):
    """项目-工具授权：is_enabled ∧ tool.is_platform_enabled 才真正可用。"""

    __tablename__ = "app_tool"
    __table_args__ = (
        sa.UniqueConstraint("app_id", "tool_code", name="app_tool_app_id_tool_code_key"),
        {"comment": "项目-工具授权：is_enabled ∧ tool.is_platform_enabled 才真正可用"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True, comment="自增主键")
    app_id: Mapped[str] = mapped_column(sa.String(32), nullable=False, comment="关联 app 表主键")
    tool_code: Mapped[str] = mapped_column(
        sa.String(64), sa.ForeignKey("agent.tool.tool_code"), nullable=False, comment="工具编码"
    )
    is_enabled: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default=sa.text("false"), comment="本 app 是否启用该工具"
    )
    override_config: Mapped[Any] = mapped_column(
        JSONB, nullable=False, server_default=jsonb_default(), comment="本 app 覆盖配置"
    )
    remark: Mapped[str | None] = mapped_column(sa.Text, comment="备注")
    operator_id: Mapped[str | None] = mapped_column(sa.String(32), comment="最后操作人")
    created_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="创建时间"
    )
    updated_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="更新时间"
    )


# ------------------------------------------------------------
# agent.skill：平台技能
# ------------------------------------------------------------
class Skill(AgentBase):
    """平台技能：全局总开关 is_platform_enabled。"""

    __tablename__ = "skill"
    __table_args__ = (
        sa.UniqueConstraint("skill_code", name="skill_skill_code_key"),
        {"comment": "平台技能：全局总开关 is_platform_enabled"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True, comment="自增主键")
    skill_code: Mapped[str] = mapped_column(sa.String(64), nullable=False, comment="程序内部唯一编码")
    skill_name: Mapped[str] = mapped_column(sa.String(128), nullable=False, comment="后台展示名称")
    description: Mapped[str | None] = mapped_column(sa.Text, comment="面向使用者的功能介绍")
    is_platform_enabled: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default=sa.text("true"), comment="平台全局总开关"
    )
    remark: Mapped[str | None] = mapped_column(sa.Text, comment="管理员内部备注")
    operator_id: Mapped[str | None] = mapped_column(sa.String(32), comment="最后操作人")
    created_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="创建时间"
    )
    updated_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="更新时间"
    )


# ------------------------------------------------------------
# agent.skill_tool_rel：skill ↔ tool 多对多
# ------------------------------------------------------------
class SkillToolRel(AgentBase):
    """技能包含的工具列表，只读展示。"""

    __tablename__ = "skill_tool_rel"
    __table_args__ = (
        sa.UniqueConstraint("skill_code", "tool_code", name="skill_tool_rel_skill_code_tool_code_key"),
        {"comment": "技能包含的工具列表，只读展示"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True, comment="自增主键")
    skill_code: Mapped[str] = mapped_column(
        sa.String(64), sa.ForeignKey("agent.skill.skill_code"), nullable=False, comment="技能编码"
    )
    tool_code: Mapped[str] = mapped_column(
        sa.String(64), sa.ForeignKey("agent.tool.tool_code"), nullable=False, comment="工具编码"
    )
    created_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="创建时间"
    )


# ------------------------------------------------------------
# agent.app_skill：项目技能授权
# ------------------------------------------------------------
class AppSkill(AgentBase):
    """项目-技能授权：is_enabled ∧ skill.is_platform_enabled 才真正可用。"""

    __tablename__ = "app_skill"
    __table_args__ = (
        sa.UniqueConstraint("app_id", "skill_code", name="app_skill_app_id_skill_code_key"),
        {"comment": "项目-技能授权：is_enabled ∧ skill.is_platform_enabled 才真正可用"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True, comment="自增主键")
    app_id: Mapped[str] = mapped_column(sa.String(32), nullable=False, comment="关联 app 表主键")
    skill_code: Mapped[str] = mapped_column(
        sa.String(64), sa.ForeignKey("agent.skill.skill_code"), nullable=False, comment="技能编码"
    )
    is_enabled: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default=sa.text("false"), comment="本 app 是否启用该技能"
    )
    remark: Mapped[str | None] = mapped_column(sa.Text, comment="备注")
    operator_id: Mapped[str | None] = mapped_column(sa.String(32), comment="最后操作人")
    created_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="创建时间"
    )
    updated_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="更新时间"
    )


# ------------------------------------------------------------
# agent.agent：平台智能体
# ------------------------------------------------------------
class Agent(AgentBase):
    """平台智能体手动总开关；LLM 可用性实时按模型链熔断器计算。"""

    __tablename__ = "agent"
    __table_args__ = (
        sa.UniqueConstraint("agent_code", name="agent_agent_code_key"),
        {"comment": "平台智能体手动总开关；LLM 可用性实时按模型链熔断器计算"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True, comment="自增主键")
    agent_code: Mapped[str] = mapped_column(sa.String(64), nullable=False, comment="程序内部唯一编码")
    agent_name: Mapped[str] = mapped_column(sa.String(128), nullable=False, comment="后台展示名称")
    description: Mapped[str | None] = mapped_column(sa.Text, comment="描述")
    is_enabled: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default=sa.text("true"), comment="管理员手动总开关"
    )
    remark: Mapped[str | None] = mapped_column(sa.Text, comment="启停原因、维护说明")
    operator_id: Mapped[str | None] = mapped_column(sa.String(32), comment="最后操作人")
    created_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="创建时间"
    )
    updated_at: Mapped[datetime] = mapped_column(
        tstz_column(), nullable=False, server_default=now_default(), comment="更新时间"
    )


__all__ = ["Agent", "AgentBase", "AppSkill", "AppTool", "Skill", "SkillToolRel", "Tool", "metadata"]
