"""契约问数工具：intent → 契约（编译）→ 执行契约。

工具分工：
  - build_query_contract ：模型只产出逻辑 intent，经门禁编译为确定性 SQL 并落库
  - execute_query        ：只执行已落库契约的 SQL，不接受任意 SQL

本文件只做工具壳（参数 schema、ToolResult 包装、异常兜底），
编译/执行/落库逻辑全部下沉到 codegenx.ai_service.metric_query 公共 API。
配置：config.qa.enabled 为总开关，在 query_service 内判断。
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from pydantic import BaseModel

from codegenx.ai_service.metric_query import QAError, compile_contract, execute_contract
from codegenx.ai_service.tools.base import BaseTool, ToolResult
from codegenx.ai_service.utils.dbutils import format_rows
from shared import log

# 结果预览上限（其余行走契约 id 二次查询）
MAX_PREVIEW = 200


def _error_result(error: QAError, **extra: Any) -> ToolResult:
    """结构化错误 JSON：错误码/候选/提示/门禁明细，供上层生成澄清卡片。"""
    payload = error.to_dict()
    report = getattr(error, "gate_report", None)
    payload["gate_report"] = report.to_list() if hasattr(report, "to_list") else []
    payload.update(extra)
    return ToolResult(success=False, message=json.dumps(payload, ensure_ascii=False))


class QueryContractRequest(BaseModel):
    """契约问数请求：intent 为逻辑意图，datasource 可选。"""

    intent: dict[str, Any]
    datasource: str | None = None


class BuildQueryContractParams(BaseModel):
    intent: dict[str, Any]
    datasource: str | None = None


class ExecuteQueryContractParams(BaseModel):
    contract_id: str | int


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
            result = await compile_contract(params, session_state)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("build_query_contract 执行异常: {}", exc)
            return ToolResult(success=False, message=f"构建查询契约失败: {exc}")

        if result.disabled:
            return ToolResult(
                success=False,
                message=("契约问数未启用（config.qa.enabled=false）。请改用 execute_postgresql 直接执行只读 SQL。"),
            )
        if not result.ok:
            return _error_result(result.error, contract_id=result.contract_id, status=result.status)

        data = {
            "contract_id": result.contract_id,
            "sql": result.sql,
            "limit": result.limit,
            "tables": result.tables,
            "time_range": result.time_range,
            "gate_report": result.gate_report,
            "warnings": result.warnings,
            "fingerprint": result.fingerprint,
            "metrics_count": result.metrics_count,
            "dimensions_count": result.dimensions_count,
        }
        output = (
            f"查询契约已构建（id={result.contract_id}，门禁通过）。\n"
            f"指标 {result.metrics_count} 个 / 维度 {result.dimensions_count} 个 / "
            f"表 {len(result.tables)} 个 / limit {result.limit}。\n"
            f"调用 execute_query(contract_id={result.contract_id}) 执行。"
        )
        return ToolResult(success=True, output=output, data=data)


class ExecuteQueryContractTool(BaseTool):
    """只执行已落库契约的 SQL；不接受任意 SQL。"""

    @property
    def name(self) -> str:
        return "execute_query"

    @property
    def label(self) -> str:
        return "data_analysis"

    @property
    def description(self) -> str:
        return (
            "执行已构建的查询契约（按 contract_id），返回查询结果。"
            "SQL 已在编译期确定性生成并落库，执行前二次校验只读安全，"
            "结果会写入快照并核对指纹，禁止传入任意 SQL。"
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "contract_id": {
                    "type": ["string", "integer"],
                    "description": "build_query_contract 返回的契约 id",
                }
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
            result = await execute_contract(params)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("execute_query 执行异常: {}", exc)
            return ToolResult(success=False, message=f"执行查询契约失败: {exc}")

        if not result.ok:
            return ToolResult(success=False, message=result.message)

        rows = result.rows
        preview = rows[:MAX_PREVIEW]
        output = f"查询结果（共 {result.row_count} 行）:\n" + format_rows(preview)
        if result.fingerprint and result.contract_fingerprint and result.fingerprint != result.contract_fingerprint:
            output += "\n⚠️ 查询结果与编译契约指纹不一致，可能存在数据口径变化，请核对。"
        return ToolResult(
            success=True,
            output=output,
            data={"rows": preview, "row_count": result.row_count, "fingerprint": result.fingerprint},
        )
