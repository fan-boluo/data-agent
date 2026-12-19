"""工具调用风险判定与人工审批闸门（BEFORE_TOOL_CALL 高风险审批专用）。

- RiskAssessment：风险展示数据（等级/原因/SQL/参数预览）；
- assess_tool_call：按 hitl 配置判定工具调用风险，None 表示放行；
- get_approval_gate：审批闸门单例，经 agent.hitl.register_gate 登记，
  由统一回传入口 agent.hitl.resolve_any 接收 approve/reject/改参。

工具相关的判定细节（工具名 / SQL 关键字 / 代码导出痕迹 / schema 边界）都收在本模块；
挂起等待、SSE 推送、回传校验恢复等机制复用通用 agent.hitl.UserAskGate。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from codegenx.ai_service.agent_runtime.hitl import PendingAsk, UserAskGate, UserReply, register_gate
from codegenx.ai_service.agent_runtime.agent_enum import AgentEventType
from codegenx.ai_service.agent_runtime.runtime_state import RuntimeSessionState
from codegenx.ai_service.utils.config import config
from db.postgres.dataset_catalog import db_name, schema_name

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


@dataclass
class RiskAssessment:
    """一次工具调用的风险判定结果（展示给审批人）。"""

    level: str  # high / medium
    reasons: list[str]
    title: str
    sql: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)

    def to_payload(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "reasons": list(self.reasons),
            "title": self.title,
            "sql": self.sql,
            "arguments": self.arguments,
        }


def _cross_schema_refs(sql: str, session_state: RuntimeSessionState | None) -> list[str]:
    """找出 SQL 中访问了当前数据集 schema 之外的表引用。

    当前数据集格式为 datasource.schema，datasource 名（如 business）也可能被模型
    写成表限定前缀，一并视为合法，避免误拦。
    """
    current_ds = str(getattr(session_state, "current_ds", "") or "") if session_state else ""
    allowed = {part.lower() for part in (db_name(current_ds), schema_name(current_ds)) if part}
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


# ── 审批闸门单例 ──────────────────────────────────────────────

_approval_gate: UserAskGate | None = None


def _approval_validator(pending: PendingAsk, value: str) -> str | None:
    return None if value in {"approve", "reject"} else "非法审批结果（仅 approve/reject）"


def get_approval_gate() -> UserAskGate:
    """审批闸门：hook 挂起高风险工具调用，前端 POST /chat/ask 回传 approve/reject。"""
    global _approval_gate
    if _approval_gate is None:
        _approval_gate = register_gate(
            UserAskGate(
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
        )
    return _approval_gate
