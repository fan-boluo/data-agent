"""契约问数工具：intent → 契约（编译）→ 执行契约。

工具分工：
  - build_query_contract ：模型只产出逻辑 intent，经 G1-G10 门禁编译为确定性 SQL 并落库
  - execute_query        ：只执行已落库契约的 SQL，不接受任意 SQL

配置：config.qa.enabled 为总开关；默认关闭时 build 工具直接返回提示。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Any

from codegenx.ai_service.semantic.contract import compiler, gates, store
from codegenx.ai_service.semantic.contract.errors import ErrorCode, QAError
from codegenx.ai_service.semantic.contract.intent import QueryIntent
from codegenx.ai_service.tools.base import BaseTool, ToolResult, ToolSession
from codegenx.ai_service.utils.config import config
from codegenx.ai_service.utils.dbutils import check_sql_safety, format_rows
from shared import log


def _error_result(error: QAError, **extra: Any) -> ToolResult:
    """结构化错误 JSON：错误码/候选/提示/门禁明细，供上层生成澄清卡片。"""
    payload = error.to_dict()
    # QAError 不强制携带门禁报告，缺失时返回空列表
    report = getattr(error, "gate_report", None)
    payload["gate_report"] = report.to_list() if hasattr(report, "to_list") else []
    payload.update(extra)
    return ToolResult(success=False, message=json.dumps(payload, ensure_ascii=False))


def _available_schemas(session_state: Any) -> list[str]:
    """会话可用白名单（"datasource.schema"），缺失时返回空表示不限制。"""
    values = getattr(session_state, "available_schemas", None)
    return [str(v) for v in (values or []) if v]


class BuildQueryContractTool(BaseTool):
    """把逻辑 intent 编译为查询契约；门禁失败以结构化错误返回。"""

    @property
    def name(self) -> str:
        return "build_query_contract"

    @property
    def label(self) -> str:
        return "data_analysis"

    @property
    def description(self) -> str:
        return (
            "把结构化查询意图（指标/维度/时间/过滤/排序/limit）编译为查询契约，"
            "返回契约 id 与确定性 SQL。所有名称必须是语义层已登记的逻辑名；"
            "若存在歧义或口径缺失，会返回候选并要求澄清，禁止自行猜测。"
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "intent": {
                    "type": "object",
                    "description": (
                        "查询意图：{intentType, metrics[], dimensions[], time, "
                        "filters[], order[], limit, compare, derived[]}"
                    ),
                },
                "datasource": {
                    "type": "string",
                    "description": "数据源名；省略时取当前会话数据集",
                },
            },
            "required": ["intent"],
        }

    async def execute(
        self,
        params: dict,
        signal: asyncio.Event | None = None,
        session_state: Any = None,
    ) -> ToolResult:
        try:
            return await self._do_execute(params, session_state)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("build_query_contract 执行异常: {}", exc)
            return ToolResult(success=False, message=f"构建查询契约失败: {exc}")

    async def _do_execute(self, params: dict, session_state: Any) -> ToolResult:
        qa = config.qa
        if not qa.enabled:
            return ToolResult(
                success=False,
                message=(
                    "契约问数未启用（config.qa.enabled=false）。"
                    "请改用 execute_postgresql 直接执行只读 SQL。"
                ),
            )

        payload = params.get("intent")
        if not isinstance(payload, dict):
            error = QAError(ErrorCode.E_INTENT_INCOMPLETE, "intent 必须是对象")
            return _error_result(error)

        sess = await ToolSession.load(params)
        explicit = str(params.get("datasource") or "").strip().split(".")[0]
        datasource = explicit or sess.db_name
        if not datasource:
            error = QAError(ErrorCode.E_INTENT_INCOMPLETE, "未选择数据集，无法构建查询契约")
            return _error_result(error)

        try:
            datasource_id, datasource_name = await store.resolve_datasource(datasource)
        except LookupError as exc:
            error = QAError(ErrorCode.E_INTENT_INCOMPLETE, str(exc), retryable=False)
            return _error_result(error)

        schema = sess.db_schema if sess.db_name == datasource else ""
        meta = await store.load_meta(datasource_id, datasource_name)
        ctx = gates.GateContext(
            datasource=datasource_name,
            datasource_id=datasource_id,
            schema=schema,
            available_schemas=_available_schemas(session_state),
            default_limit=qa.default_limit,
            max_limit=qa.max_limit,
            timezone=qa.timezone,
            default_basis=qa.default_basis,
            default_preset=qa.default_preset,
            max_join_hops=config.semantic.max_join_hops,
        )

        try:
            intent = QueryIntent.parse(payload)
            resolved, report = gates.run_gates(intent, meta, ctx)
            sql, sql_params, contract = compiler.compile_query(resolved, intent)
        except QAError as exc:
            contract_id = await self._save_rejected(sess, datasource_name, datasource_id, payload, exc)
            return _error_result(
                exc,
                contract_id=contract_id,
                status="rejected",
            )

        contract_id = await store.save_contract(
            datasource_id=datasource_id,
            datasource=datasource_name,
            intent=intent.model_dump(),
            contract=contract,
            sql=sql,
            params=sql_params,
            status="compiled",
            gate_report=report.to_list(),
            user_id=sess.user_id,
            app_id=sess.app_id,
            session_id=sess.session_id,
            turn_id=sess.request_id,
        )

        data = {
            "contract_id": contract_id,
            "status": "compiled",
            "sql": sql,
            "limit": resolved.limit,
            "tables": resolved.tables,
            "time_range": (
                {
                    "start": resolved.time.start.isoformat(),
                    "end": resolved.time.end.isoformat(),
                    "preset": resolved.time.preset,
                }
                if resolved.time else None
            ),
            "gate_report": report.to_list(),
            "clarifications": [],
            "warnings": resolved.notes,
            "fingerprint": contract.get("fingerprint", ""),
        }
        return ToolResult(
            success=True,
            data=json.dumps(data, ensure_ascii=False),
            render=(
                f"契约已生成 #{contract_id}"
                f"（{len(resolved.metrics)} 指标 / {len(resolved.dimensions)} 维度）"
            ),
            extras={
                "contract_id": contract_id,
                "sql": sql,
                "rows_preview": [],
                "row_count": 0,
            },
        )

    @staticmethod
    async def _save_rejected(
        sess: ToolSession,
        datasource: str,
        datasource_id: int,
        payload: dict,
        error: QAError,
    ) -> int:
        """失败契约留痕，便于回放与门禁统计；落库异常不影响错误返回。"""
        report = getattr(error.gate_report, "to_list", lambda: [])()
        try:
            return await store.save_contract(
                datasource_id=datasource_id,
                datasource=datasource,
                intent=payload,
                contract={},
                sql="",
                params=[],
                status="rejected",
                error_code=error.code.value,
                gate_report=report,
                user_id=sess.user_id,
                app_id=sess.app_id,
                session_id=sess.session_id,
                turn_id=sess.request_id,
            )
        except Exception as exc:
            log.warning("失败契约落库异常（忽略）: {}", exc)
            return 0


class ExecuteQueryTool(BaseTool):
    """执行已落库契约：重新做只读安全校验后执行契约 SQL。"""

    @property
    def name(self) -> str:
        return "execute_query"

    @property
    def label(self) -> str:
        return "data_analysis"

    @property
    def description(self) -> str:
        return (
            "执行由 build_query_contract 生成的查询契约，返回只读结果表格。"
            "只接受 contract_id，不接受任意 SQL；跨数据集或多语句会被拒绝。"
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "contract_id": {
                    "type": "string",
                    "description": "build_query_contract 返回的契约 id",
                },
            },
            "required": ["contract_id"],
        }

    async def execute(
        self,
        params: dict,
        signal: asyncio.Event | None = None,
        session_state: Any = None,
    ) -> ToolResult:
        try:
            return await self._do_execute(params)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("execute_query 执行异常: {}", exc)
            return ToolResult(success=False, message=f"契约执行失败: {exc}")

    async def _do_execute(self, params: dict) -> ToolResult:
        raw_id = str(params.get("contract_id") or "").strip()
        if not raw_id.isdigit():
            return ToolResult(success=False, message="contract_id 非法")

        row = await store.load_contract(int(raw_id))
        if not row:
            return ToolResult(success=False, message=f"契约不存在: {raw_id}")
        if row["status"] != "compiled":
            return ToolResult(
                success=False,
                message=(
                    f"契约状态为 {row['status']}"
                    f"{('（' + row['error_code'] + '）') if row.get('error_code') else ''}，不可执行"
                ),
            )

        sql = str(row.get("resolved_sql") or "").strip()
        contract = row.get("contract_json") or {}
        sql_params = list(row.get("params") or [])
        if not sql:
            return ToolResult(success=False, message="契约缺少 SQL，不可执行")

        # 执行前只读复核：安全检查 + 单语句 + 无注释
        try:
            check_sql_safety(sql)
        except ValueError as exc:
            return ToolResult(success=False, message=str(exc))
        body = sql.rstrip().rstrip(";")
        if any(token in body for token in (";", "--", "/*", "*/")):
            return ToolResult(success=False, message="契约 SQL 含多语句或注释，拒绝执行")

        sess = await ToolSession.load(params)
        db_name = str(row.get("datasource") or "").strip()
        if not db_name:
            return ToolResult(success=False, message="契约缺少数据源信息，不可执行")
        if sess.db_name and sess.db_name != db_name:
            return ToolResult(
                success=False,
                message=f"契约数据源（{db_name}）与当前数据集（{sess.db_name}）不一致，禁止跨数据集执行",
            )

        schema = str(contract.get("schema") or "").strip()

        from codegenx.ai_service.agent.db import postgres_manager
        rows = await postgres_manager.query(db_name, sql, schema=schema, params=sql_params)
        row_count = len(rows)
        fingerprint = _result_fingerprint(rows)

        try:
            await store.save_snapshot(
                contract_id=int(raw_id),
                turn_id=sess.request_id,
                row_count=row_count,
                data_version="",
                result_fingerprint=fingerprint,
            )
            await store.touch_contract_result(int(raw_id), fingerprint)
        except Exception as exc:
            log.warning("结果快照落库异常（忽略）: {}", exc)

        output = f"查询结果（共 {row_count} 行）:\n" + format_rows(rows)
        return ToolResult(
            success=True,
            data=output,
            render=f"契约 #{raw_id} 执行成功（{row_count} 行）",
            extras={
                "contract_id": int(raw_id),
                "rows_preview": rows[:10],
                "row_count": row_count,
                "result_fingerprint": fingerprint,
            },
        )


def _result_fingerprint(rows: list[dict]) -> str:
    """结果指纹：列集合 + 行内容，用于一致性回归。"""
    columns = sorted(rows[0].keys()) if rows else []
    payload = {"columns": columns, "rows": rows}
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()
