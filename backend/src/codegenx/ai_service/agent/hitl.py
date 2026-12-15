"""Human-in-the-loop 用户交互闸门（通用）：高风险审批与用户交互共用同一机制。

两类入口、一个闸门类：
- 审批：BEFORE_TOOL_CALL hook（tool_guards.hitl_approval_guard）在工具执行前挂起，
        前端 POST /chat/ask 回传 approve/reject/改参后执行；
- 交互：ask_user 等工具在请求内阻塞挂起，前端 POST /chat/ask 回传点选或自由填写。

链路：调用方组 payload → 注册 PendingAsk(future) → SSE 推事件 → 前端回传
      → resolve 校验后恢复 future → 调用方拿到 UserReply 继续。
兜底：timeout 内无人回复返回 answered=False（调用方按语义兜底：
      审批视为拒绝、交互视为按默认假设继续）；用户停止请求随 stop_signal 终止。
"""

from __future__ import annotations

import asyncio
import re
import time
import uuid
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any, Callable

from codegenx.ai_service.agent.agent_schema import AgentEventType, AgentState
from codegenx.ai_service.agent.runtime_schema import RuntimeSessionState, TurnStoppedError
from codegenx.ai_service.hitl.tool_approval import RiskAssessment
from codegenx.ai_service.utils.config import config
from db.postgres.dataset_catalog import db_name, schema_name
from shared import log

# ── 风险策略常量 ──────────────────────────────────────────────

# 直接写文件/执行命令类工具：一律视为写操作
WRITE_TOOL_NAMES = {"write_file", "edit_file", "delete_file", "run_bash", "bash", "execute_command"}
# 落盘导出类工具
EXPORT_TOOL_NAMES = {"write_file", "edit_file"}

# SQL 写操作/DDL/DCL 关键字（execute_postgresql 自身有只读守卫，这里提前拦给审批人看）
_WRITE_SQL_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|RENAME|GRANT|REVOKE|COPY|VACUUM)\b",
    re.IGNORECASE,
)
_WHERE_RE = re.compile(r"\bWHERE\b", re.IGNORECASE)
_LIMIT_RE = re.compile(r"\bLIMIT\s+(\d+)", re.IGNORECASE)
# 只取 FROM/JOIN 后的 schema.table，避免把 a.column 误判成跨 schema
_TABLE_REF_RE = re.compile(r"\b(?:FROM|JOIN)\s+([A-Za-z_][\w$]*)\.([A-Za-z_][\w$]*)", re.IGNORECASE)
_SYSTEM_SCHEMAS = {"pg_catalog", "information_schema"}
# run_python 代码里的导出痕迹
_EXPORT_CODE_RE = re.compile(r"(to_csv|to_excel|to_parquet|open\s*\([^)]*['\"]w|savetxt|savefig)", re.IGNORECASE)





def _current_schema(session_state: RuntimeSessionState | None) -> str:
    current_db = getattr(session_state, "current_db", None) if session_state else None
    return schema_name(str(current_db)) if current_db else ""


def _cross_schema_refs(sql: str, session_state: RuntimeSessionState | None) -> list[str]:
    """找出 SQL 中访问了当前数据集 schema 之外的表引用。

    当前数据集格式为 datasource.schema，datasource 名（如 business）也可能被模型
    写成表限定前缀，一并视为合法，避免误拦。
    """
    current_db = str(getattr(session_state, "current_db", "") or "") if session_state else ""
    allowed = {part.lower() for part in (db_name(current_db), schema_name(current_db)) if part}
    refs: list[str] = []
    for schema, table in _TABLE_REF_RE.findall(sql):
        lowered = schema.lower()
        if lowered in _SYSTEM_SCHEMAS or lowered in allowed:
            continue
        refs.append(f"{schema}.{table}")
    return refs


def assess_tool_call(
    tool_name: str,
    arguments: dict[str, Any],
    session_state: RuntimeSessionState | None = None,
) -> RiskAssessment | None:
    """按 hitl 配置判定风险；None 表示放行（无需审批）。"""
    cfg = config.hitl
    if not cfg.enabled:
        return None

    sql = str(arguments.get("sql") or "").strip()
    code = str(arguments.get("code") or arguments.get("script") or "")
    args_preview = {
        k: (v if not isinstance(v, str) or len(v) <= 2000 else v[:2000] + "...") for k, v in arguments.items()
    }

    # 1) 写操作：写文件/执行命令，或 SQL 命中写关键字
    if cfg.require_write:
        if tool_name in WRITE_TOOL_NAMES:
            return RiskAssessment("high", ["写操作"], f"{tool_name}：写文件/执行命令", arguments=args_preview)
        if sql and _WRITE_SQL_RE.search(sql):
            return RiskAssessment("high", ["写操作"], f"{tool_name}：SQL 含写操作/DDL", sql=sql, arguments=args_preview)

    # 2) 跨 schema 访问：可能导致越权读取其他数据集
    if cfg.require_cross_schema and sql:
        cross = _cross_schema_refs(sql, session_state)
        if cross:
            return RiskAssessment(
                "high",
                ["跨 schema 访问"],
                f"{tool_name}：访问了当前数据集之外的 schema",
                sql=sql,
                arguments=args_preview,
            )

    # 3) 导出/落盘：文件写入与 python 代码中的导出调用
    if cfg.require_export and (tool_name in EXPORT_TOOL_NAMES or (code and _EXPORT_CODE_RE.search(code))):
        return RiskAssessment("medium", ["导出/落盘"], f"{tool_name}：结果写入磁盘", sql=sql, arguments=args_preview)

    # 4) 大范围扫描：无 WHERE 且无 LIMIT，或 LIMIT 超过行数阈值
    if cfg.require_full_scan and sql:
        limit_match = _LIMIT_RE.search(sql)
        if limit_match and int(limit_match.group(1)) > cfg.max_scan_rows:
            return RiskAssessment(
                "medium",
                ["扫描行数超阈值"],
                f"{tool_name}：LIMIT {limit_match.group(1)} 超过 {cfg.max_scan_rows}",
                sql=sql,
                arguments=args_preview,
            )
        if not _WHERE_RE.search(sql) and not limit_match:
            return RiskAssessment(
                "medium", ["全表扫描"], f"{tool_name}：SQL 无 WHERE 且无 LIMIT", sql=sql, arguments=args_preview
            )
    return None


# ── 通用交互闸门（审批 / 用户交互 / 未来新交互场景共用一个类） ──────────────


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
            "options": [
                {"value": o.value, "label": o.label, "desc": o.desc} for o in self.options
            ],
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
    edited_arguments: dict[str, Any] | None = None  # 审批改参（approve_with_edit）专用


@dataclass
class PendingAsk:
    ask_id: str
    kind: str  # approval / ask / 未来其他交互类型
    session_id: str
    request_id: str
    tool_call_id: str
    payload: dict[str, Any]  # 事件展示数据（原样透传前端）
    future: asyncio.Future[UserReply]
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
        tool_call_id: str = "",
        timeout: float | None = None,
    ) -> UserReply:
        """挂起等待用户回复；timeout 仅在覆盖配置默认值时传。

        payload 接受固化 AskPayload（推荐）或既有 dict 形态（兼容），
        内部统一转为 dict 透传。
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
            tool_call_id=tool_call_id,
            payload=payload_dict,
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
                    "tool_call_id": pending.tool_call_id,
                    "timeout_seconds": timeout,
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
                "tool_call_id": p.tool_call_id,
                "payload": dict(p.payload),
                "created_at": p.created_at,
            }
            for p in self._pending.values()
            if p.request_id == str(request_id)
        ]


# ── 回传校验器 ──────────────────────────────────────────────


def _approval_validator(pending: PendingAsk, value: str) -> str | None:
    return None if value in {"approve", "reject"} else "非法审批结果（仅 approve/reject）"


def _ask_validator(pending: PendingAsk, value: str) -> str | None:
    """交互卡回传校验：候选 value 之一，或开启自由填写时的非空文本。"""
    stripped = value.strip()
    if not stripped:
        return "回传内容为空"
    option_values = {
        str(o.get("value") or o.get("label") or "").strip()
        for o in (pending.payload.get("options") or [])
    }
    option_values.discard("")
    if stripped in option_values:
        return None
    if pending.payload.get("allow_input"):
        return None
    return "非法选项（不在候选中，且该卡未开启自由填写）"


# ── 闸门单例 ──────────────────────────────────────────────

_approval_gate: UserAskGate | None = None
_ask_gate: UserAskGate | None = None


def get_approval_gate() -> UserAskGate:
    """审批闸门：hook 挂起高风险工具调用，前端 POST /chat/ask 回传 approve/reject。"""
    global _approval_gate
    if _approval_gate is None:
        _approval_gate = UserAskGate(
            kind="approval",
            event_type=AgentEventType.APPROVAL_REQUIRED,
            id_field="approval_id",  # 前端 useApproval 依赖该字段名，勿改
            enabled=lambda: config.hitl.enabled and not config.hitl.auto_approve,
            timeout=lambda: config.hitl.timeout_seconds,
            bypass_reply=lambda: UserReply(
                answered=True, value="approve", reason="hitl 未启用或 auto_approve，自动放行"
            ),
            validator=_approval_validator,
        )
    return _approval_gate


def get_ask_gate() -> UserAskGate:
    """通用交互闸门：ask_user 等工具请求内阻塞，前端 POST /chat/ask 回传。"""
    global _ask_gate
    if _ask_gate is None:
        _ask_gate = UserAskGate(
            kind="ask",
            event_type=AgentEventType.ASK_REQUIRED,
            id_field="ask_id",
            enabled=lambda: config.hitl.ask_enabled,
            timeout=lambda: config.hitl.ask_timeout_seconds,
            bypass_reply=lambda: UserReply(answered=False, reason="用户交互未启用"),
            validator=_ask_validator,
        )
    return _ask_gate


def resolve_any(
    ask_id: str,
    *,
    value: str,
    reason: str = "",
    edited_arguments: dict[str, Any] | None = None,
) -> bool:
    """跨闸门回传：统一 /chat/ask 端点不必知道回复挂在哪个闸门。"""
    for gate in (get_approval_gate(), get_ask_gate()):
        if gate.resolve(ask_id, value=value, reason=reason, edited_arguments=edited_arguments):
            return True
    return False
