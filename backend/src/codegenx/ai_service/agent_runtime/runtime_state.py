from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from codegenx.ai_service.agent_runtime.agent_enum import AgentState
from codegenx.ai_service.context.common_context import CommonContext
from codegenx.ai_service.agent_runtime.ai_schema import UserAIRequest


class TurnStoppedError(Exception):
    pass


@dataclass
class SubAgentInfo:
    """子 agent 运行时观测元信息（dispatch_agent 生命周期登记）。

    用途：SSE 进度/看板展示、防同名重复派发、运行态观测。
    """

    agent_name: str = ""
    task_id: str = ""
    started_at: float = 0.0
    finished_at: float = 0.0
    success: bool | None = None
    message: str = ""
    # 失败重试计数（仅作观测/leader 侧换派决策参考，dispatch 层不自动外重试）
    retry_count: int = 0


@dataclass
class ActivateTurn:
    """turn 级请求执行状态机（基础设施层，单/多 agent 链路共用）。

    单 agent 链路（AgentRuntime）已退役；span 引用（active_span_refs）随
    monitor 双轨采集一起删除，链路追踪统一走 telemetry（trace 模块）。
    """

    round_counter: int = 0  # 跨 agent 路由轮次（多 agent 链路的循环边界）
    state: AgentState = AgentState.IDLE  # 一次turn的状态
    started_at: float = 0.0
    finished_at: float = 0.0
    error_text: str = ""
    # 本轮各工具调用次数（tool_name → 次数；每个请求重建 ActivateTurn，天然按 turn 归零）
    tool_call_counts: dict[str, int] = field(default_factory=dict)
    # 本轮派发的子 agent 运行时观测（dispatch_agent 登记生命周期）
    # key=agent_name + task_id（防同轮同 agent 多次派发）
    active_sub_agents: dict[str, SubAgentInfo] = field(default_factory=dict)


def raise_if_stop_signal(session_state: RuntimeSessionState) -> None:
    if session_state.stop_signal.is_set():
        raise TurnStoppedError(session_state.stop_reason or "user-stop")


@dataclass
class RuntimeSessionState:
    """Persistent session state. Per-request fields are reset by _reset_request_state.

    P2 瘦身：runtime/session_manager/task_manager 成员对象已删除——
    引擎是全局组件（get_app().runtime），落盘与任务看板是无状态服务
    （get_app().session_io / get_app().tasks），ids 一律作调用参数。
    """

    session_id: str
    request: UserAIRequest
    context: CommonContext | None = (
        None  # 整个会话的上下文管理（由 on_session_start hook 初始化，运行时为 SessionContext）
    )
    # P4 §10.3：会话归属智能体（请求 metadata.agent_name；空=默认智能体，现行为不变）
    agent_name: str = ""

    # session 中的请求任务
    request_lock: asyncio.Lock = field(default_factory=asyncio.Lock)  # 获取请求任务锁
    pending_requests: list[UserAIRequest] = field(default_factory=list)  # 等待的请求
    active_tasks: dict[str, asyncio.Task[Any]] = field(default_factory=dict)  # 活跃的请求任务
    activate_turn: ActivateTurn = field(default_factory=ActivateTurn)  # 当前获取的turn

    # Session lifecycle
    started_at: datetime | None = None
    last_activity_at: float = 0.0
    state: AgentState = AgentState.IDLE
    processing: bool = False
    closed: bool = False
    close_signal: asyncio.Event = field(default_factory=asyncio.Event)  # 用于 event 通知替代忙等轮询
    stop_signal: asyncio.Event = field(default_factory=asyncio.Event)
    stop_reason: str = ""
    worker_task: asyncio.Task | None = None  # 一个携程任务

    # HITL 用户交互：当前请求挂起的待回复项（ask_id → {kind, payload, created_at}；
    # future 在 hitl.UserAskGate，审批与交互工具共用）
    pending_asks: dict[str, dict[str, Any]] = field(default_factory=dict)

    # B8 问数路由（docs/问数设计.md §3.1）：本轮路由决策（qa.router.RouteDecision）。
    # 每请求由 execute_request 写入，全链消费：入口 agent 选型（AutoPlanManager）、
    # 工具级守卫硬强制（tool_guards）、trace 按 decision_id 归因。
    route_decision: Any = None

    # 说明：Supervisor 编排共享状态已收敛至任务看板（按 request 落盘），
    # RuntimeSessionState 保持纯运行时调度职责。

    def touch(self) -> None:
        self.last_activity_at = time.time()

    @property
    def trace_id(self) -> str:
        return str(getattr(self.request, "trace_id", "") or "")

    @property
    def app_id(self) -> str:
        return str(getattr(self.request, "app_id", "main") or "main")

    @property
    def schema_name(self) -> str | None:
        """项目自建 schema 名（文件/项目库隔离），与业务数据集无关。"""
        return getattr(self.request, "schema_name", None)

    @property
    def available_ds(self) -> list[str]:
        """当前用户有权限的业务数据集白名单（db.schema；真源 dataset_catalog）。"""
        return list(getattr(self.request, "available_ds", None) or [])

    @property
    def current_ds(self) -> str | None:
        """用户当前选择的业务数据集（db.schema）；未选择时为 None。"""
        return getattr(self.request, "current_ds", None)

    @property
    def current_dataset(self) -> tuple[str, str]:
        """当前数据集拆为 (datasource 库名, schema)；未选择时取白名单唯一项，仍无法确定返回空串。"""
        from db.postgres.dataset_catalog import ds_parts

        current = str(self.current_ds or "").strip()
        if current:
            return ds_parts(current)
        available = self.available_ds
        if len(available) == 1:
            return ds_parts(available[0])
        return "", ""

    @property
    def user_id(self) -> str:
        return str(getattr(self.request, "user_id", "") or "")

    @property
    def request_id(self) -> str:
        return str(getattr(self.request, "request_id", "") or "")

    @property
    def client_version(self) -> str:
        return str(getattr(self.request, "client_version", "ai-service") or "ai-service")

    @property
    def audit_context(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "trace_id": self.trace_id,
            "app_id": self.app_id,
            "user_id": self.user_id,
            "request_id": self.request.request_id,
        }

    @property
    def publish_context(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "request_id": self.request.request_id,
            "round_counter": self.activate_turn.round_counter,
        }
