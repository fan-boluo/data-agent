"""权限子包：业务角色（biz_role）、数据范围（role_scope）与行列策略的管理端维护。

0014 起业务角色独立于 semantic.biz_role，与 platform 系统角色分治；
数据权限主体来自 biz_role.id，平台身份与功能权限仍归 platform.role / user_role。
"""

from codegenx.ai_service.semantic.policy import biz_role_service, policy_service

__all__ = ["biz_role_service", "policy_service"]
