"""B1 澄清适配器：澄清卡 → HITL 交互闸门，返回用户回执。

本模块是 disambiguate 子包唯一的 agent 层 IO 边界：
  - 用例层只依赖 Clarifier 协议，不感知闸门实现；测试可注入假澄清器；
  - hitl 延迟导入，避免 semantic 与 agent 在模块加载期形成循环依赖。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from codegenx.ai_service.agent_runtime.hitl import UserReply
    from codegenx.ai_service.semantic.retrieval.disambiguate.dto import ClarificationCard


@runtime_checkable
class Clarifier(Protocol):
    """澄清器协议：把澄清卡交给用户，带回执。"""

    async def clarify(self, card: ClarificationCard, session_state: Any) -> UserReply: ...


class HitlClarifier:
    """默认实现：澄清卡直出固化 payload，请求内阻塞等用户点选。"""

    async def clarify(self, card: ClarificationCard, session_state: Any) -> UserReply:
        from codegenx.ai_service.agent_runtime.hitl import get_ask_gate

        return await get_ask_gate().request(session_state, card.to_ask_payload())
