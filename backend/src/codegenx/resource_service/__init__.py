"""平台资源与项目授权域：对外公共 API。

调用方（ai_service 运行时、app_service 建项目）只依赖本模块导出的用例函数，
不直接引用内部子包，内部结构调整不影响调用方。
"""

from __future__ import annotations

from .agent.res_agent_service import get_unavailable_agent_names
from .grant.service import init_app_grants, remove_app_grants
from .skill.res_skill_service import get_disabled_skill_codes
from .tool.res_tool_service import get_disabled_tool_codes

__all__ = [
    "get_disabled_skill_codes",
    "get_disabled_tool_codes",
    "get_unavailable_agent_names",
    "init_app_grants",
    "remove_app_grants",
]
