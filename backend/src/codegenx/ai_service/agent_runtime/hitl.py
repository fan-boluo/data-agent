"""通用用户交互闸门：请求内挂起等用户回复（与具体业务场景解耦）。

链路：调用方组 payload → 注册 PendingAsk(future) → SSE 推事件 → 前端回传
      → resolve 校验后恢复 future → 调用方拿到 UserReply 继续。
兜底：timeout 内无人回复返回 answered=False（调用方按各自语义兜底：
      审批视为拒绝、交互视为按默认假设继续）；用户停止请求随 stop_signal 终止。

本模块只提供机制，不感知任何工具/业务语义：审批闸门、ask_user 交互卡等
各自在所属模块构造闸门并 register_gate 登记，统一由 resolve_any 定位回传。
事件字段差异（审批沿用 approval_id / 交互用 ask_id）由构造参数参数化。
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any

from codegenx.ai_service.agent_runtime.agent_enum import AgentEventType, AgentState
from codegenx.ai_service.agent_runtime.runtime_state import RuntimeSessionState, TurnStoppedError
from codegenx.ai_service.utils.config import config
from shared import log


@dataclass(frozen=True)
class AskOption:
    """交互卡选项（固化格式）。"""

    value: str  # 回传通道匹配键（点选回传 value）
    label: str  # 展示名
    desc: str = ""  # 差异说明一句话


@dataclass(frozen=True)
class AskPayload:
    """交互卡 payload（固化）：构建方直接产出本类，调用点零格式转换。

    闸门内部统一 to_dict() 后透传前端（SSE 事件 / pending 留痕 / 回传校验
    共用同一 dict 形态：question / options[{value,label,desc}] / allow_input / title）。
    """

    question: str
    options: tuple[AskOption, ...] = ()
    allow_input: bool = True
    title: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "question": self.question,
            "options": [{"value": o.value, "label": o.label, "desc": o.desc} for o in self.options],
            "allow_input": self.allow_input,
        }


@dataclass
class UserReply:
    """一次用户交互的回执（通用）。

    answered=False 表示未拿到有效回复（闸门未启用/超时/未答），
    调用方按各自语义兜底：审批视为拒绝、交互视为按默认假设继续。
    """

    answered: bool
    value: str = ""  # approve / reject / 选项 value / 自由填写文本
    reason: str = ""
    edited_arguments: dict[str, Any] | None = None  # 回传附带的改写数据（如审批改参）


@dataclass
class PendingAsk:
    ask_id: str
    kind: str  # 场景标识，由调用方定义
    session_id: str
    request_id: str
    payload: dict[str, Any]  # 事件展示数据（原样透传前端）
    future: asyncio.Future[UserReply]
    context: dict[str, Any] = field(default_factory=dict)  # 调用方附加字段，原样并入 SSE data
    created_at: float = field(default_factory=time.time)


# 回传校验器：返回 None 表示通过，返回错误文案表示拒绝回传
AskValidator = Callable[[PendingAsk, str], str | None]


class UserAskGate:
    """通用请求内阻塞交互闸门：挂起 future + SSE 推事件 + 外部 resolve 回传。

    所有「挂起等用户回复」场景共用本类，差异全部参数化：
    - kind / event_type / id_field：SSE 事件语义与前端兼容字段名
      （审批事件沿用 approval_id——前端 useApproval 依赖，勿改；新交互统一 ask_id）；
    - enabled / timeout / bypass_reply：闸门关闭时的直返值（审批=自动放行，交互=未答兜底）；
    - validator：回传校验（审批限 approve/reject；交互限候选值或自由填写）。

    单进程部署（网关与 ai_service 同 app），future 存活于同一事件循环；
    若后续拆进程，需将 resolve 改成跨进程信号（Redis pub/sub）。
    """

    def __init__(
        self,
        *,
        kind: str,
        event_type: AgentEventType,
        id_field: str,
        enabled: Callable[[], bool],
        timeout: Callable[[], float],
        bypass_reply: Callable[[], UserReply],
        validator: AskValidator | None = None,
    ) -> None:
        self.kind = kind
        self.event_type = event_type
        self.id_field = id_field
        self._enabled = enabled
        self._timeout = timeout
        self._bypass_reply = bypass_reply
        self._validator = validator
        self._pending: dict[str, PendingAsk] = {}

    # ── 挂起 ──────────────────────────────────────────────
    async def request(
        self,
        session_state: RuntimeSessionState,
        payload: AskPayload | Mapping[str, Any],
        *,
        context: Mapping[str, Any] | None = None,
        timeout: float | None = None,
    ) -> UserReply:
        """挂起等待用户回复；timeout 仅在覆盖配置默认值时传。

        payload 接受固化 AskPayload（推荐）或既有 dict 形态（兼容），
        内部统一转为 dict 透传。context 为调用方附加的 SSE 字段（如工具调用 id）。
        """
        if not self._enabled():
            return self._bypass_reply()
        timeout = float(timeout if timeout is not None else self._timeout())

        payload_dict = payload.to_dict() if isinstance(payload, AskPayload) else dict(payload)
        ask_id = uuid.uuid4().hex[:12]
        pending = PendingAsk(
            ask_id=ask_id,
            kind=self.kind,
            session_id=session_state.session_id,
            request_id=session_state.request_id,
            payload=payload_dict,
            context=dict(context or {}),
            future=asyncio.get_running_loop().create_future(),
        )
        self._pending[ask_id] = pending
        # 会话侧留痕（可查询/排障；future 本体不外泄）
        session_state.pending_asks[ask_id] = {
            "kind": self.kind,
            "payload": payload_dict,
            "created_at": pending.created_at,
        }
        try:
            await self._publish(session_state, pending, timeout)
            log.info(
                "[hitl] 等待用户回复 kind={} id={} timeout={}s payload_keys={}",
                self.kind,
                ask_id,
                timeout,
                sorted(payload_dict.keys()),
            )
            return await self._wait(pending, session_state, timeout)
        finally:
            self._pending.pop(ask_id, None)
            session_state.pending_asks.pop(ask_id, None)

    async def _wait(
        self,
        pending: PendingAsk,
        session_state: RuntimeSessionState,
        timeout: float,
    ) -> UserReply:
        stop_task = asyncio.create_task(session_state.stop_signal.wait())
        try:
            done, _ = await asyncio.wait(
                {pending.future, stop_task},
                timeout=timeout,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if stop_task in done and stop_task.result():
                raise TurnStoppedError(session_state.stop_reason or "user-stop")
            if pending.future in done:
                reply = pending.future.result()
                log.info(
                    "[hitl] 收到用户回复 kind={} id={} value={}",
                    pending.kind,
                    pending.ask_id,
                    reply.value,
                )
                return reply
            log.warning("[hitl] 交互超时 kind={} id={} timeout={}s", pending.kind, pending.ask_id, timeout)
            return UserReply(answered=False, reason=f"超时（{timeout:.0f}s）未获得用户回复")
        finally:
            stop_task.cancel()
            with suppress(asyncio.CancelledError):
                await stop_task

    async def _publish(
        self,
        session_state: RuntimeSessionState,
        pending: PendingAsk,
        timeout: float,
    ) -> None:
        from codegenx.ai_service.system_app import get_app

        try:
            await get_app().message_bus.publish_runtime_event(
                session_state.publish_context,
                event_type=self.event_type,
                state=AgentState.RUNNING,
                data={
                    self.id_field: pending.ask_id,
                    "kind": pending.kind,
                    "request_id": pending.request_id,
                    "session_id": pending.session_id,
                    "timeout_seconds": timeout,
                    **pending.context,
                    **pending.payload,
                },
            )
        except Exception as exc:  # 推不出去也要让前端能通过 GET 查询（记录日志即可）
            log.warning("[hitl] 事件推送失败 kind={} id={}: {}", pending.kind, pending.ask_id, exc)

    # ── 恢复 ──────────────────────────────────────────────
    def resolve(
        self,
        ask_id: str,
        *,
        value: str,
        reason: str = "",
        edited_arguments: dict[str, Any] | None = None,
    ) -> bool:
        pending = self._pending.get(str(ask_id))
        if pending is None or pending.future.done():
            return False
        value = str(value)
        if self._validator is not None:
            error = self._validator(pending, value)
            if error:
                log.info("[hitl] 回传被拒 kind={} id={} value={} reason={}", pending.kind, ask_id, value, error)
                return False
        pending.future.set_result(
            UserReply(answered=True, value=value, reason=reason, edited_arguments=edited_arguments)
        )
        return True

    def pending_of_request(self, request_id: str) -> list[dict[str, Any]]:
        """某请求下待回复项（前端断线重连后可补拉）。"""
        return [
            {
                "ask_id": p.ask_id,
                "kind": p.kind,
                "payload": dict(p.payload),
                "context": dict(p.context),
                "created_at": p.created_at,
            }
            for p in self._pending.values()
            if p.request_id == str(request_id)
        ]

    def pending_all(self) -> list[dict[str, Any]]:
        """全部待回复项（无人值守自动应答等内部场景使用）。"""
        return [
            {
                "ask_id": p.ask_id,
                "payload": dict(p.payload),
                "context": dict(p.context),
            }
            for p in self._pending.values()
        ]


# ── 闸门注册与统一回传 ──────────────────────────────────────

_registered_gates: list[UserAskGate] = []


def register_gate(gate: UserAskGate) -> UserAskGate:
    """登记闸门，使其可被 /chat/ask 统一回传端点定位（各业务模块自行登记）。"""
    if not any(existing is gate for existing in _registered_gates):
        _registered_gates.append(gate)
    return gate


def resolve_any(
    ask_id: str,
    *,
    value: str,
    reason: str = "",
    edited_arguments: dict[str, Any] | None = None,
) -> bool:
    """跨闸门回传：统一 /chat/ask 端点不必知道回复挂在哪个闸门。"""
    for gate in tuple(_registered_gates):
        if gate.resolve(ask_id, value=value, reason=reason, edited_arguments=edited_arguments):
            return True
    return False


# ── 通用交互闸门单例（ask_user 等交互工具） ────────────────────

_ask_gate: UserAskGate | None = None


def _ask_validator(pending: PendingAsk, value: str) -> str | None:
    """交互卡回传校验：候选 value 之一，或开启自由填写时的非空文本。"""
    stripped = value.strip()
    if not stripped:
        return "回传内容为空"
    option_values = {
        str(o.get("value") or o.get("label") or "").strip() for o in (pending.payload.get("options") or [])
    }
    option_values.discard("")
    if stripped in option_values:
        return None
    if pending.payload.get("allow_input"):
        return None
    return "非法选项（不在候选中，且该卡未开启自由填写）"


def get_ask_gate() -> UserAskGate:
    """通用交互闸门：ask_user 等工具请求内阻塞，前端 POST /chat/ask 回传。"""
    global _ask_gate
    if _ask_gate is None:
        _ask_gate = register_gate(
            UserAskGate(
                kind="ask",
                event_type=AgentEventType.ASK_REQUIRED,
                id_field="ask_id",
                enabled=lambda: config.hitl.ask_enabled,
                timeout=lambda: config.hitl.ask_timeout_seconds,
                bypass_reply=lambda: UserReply(answered=False, reason="用户交互未启用"),
                validator=_ask_validator,
            )
        )
    return _ask_gate
