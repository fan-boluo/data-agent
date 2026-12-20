"""query_metric —— 问数一步工具壳：结构化 intent → 契约编译 → 执行。

B6 链路切换后唯一的问数入口：一次调用完成编译+执行，模型只产出逻辑 intent
（指标/维度/时间/过滤/排序），全部门禁（语义/权限/就绪/口径/安全）在编译执行
链路内自动完成。旧两步工具（build_query_contract / execute_query）已废弃。

工具壳只做三件事：入参解析、调用 metric_query.run_query_metric 一步用例、
ToolResult 组装。编译/执行/列口径推导/追问基线继承等业务逻辑全部下沉到
codegenx.ai_service.metric_query（入口 query_service.run_query_metric，编译 compile_service、
执行 execute/execute_service、验算 verify）：
  - 数据源不向模型开放：一律取 session_state.current_ds（会话当前数据集）；
  - 追问不传契约 id：基线由平台按会话查库（intent 缺 metrics/fields 即追问）；
  - agent 误传的 datasource/followupContractId 由服务层直接忽略（不在 schema 内）。

G12 数值合理性列口径：由编译层按指标卡声明显式带出（output_format → 比率列、
COUNT 聚合 → 计数列、DIVIDE 公式 → 比率列），推导在 metric_query.verify；
未声明不传。指标对齐（消歧）已独立为 tools/resolve_metrics.py：agent 先对齐再查。
"""

from __future__ import annotations

import asyncio
import json
import traceback
from typing import Any

from codegenx.ai_service.agent_runtime.runtime_state import RuntimeSessionState
from codegenx.ai_service.metric_query import QAError, run_query_metric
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


class QueryMetricTool(BaseTool):
    """问数一步工具：intent 编译为契约（全门禁）并立即执行，返回查询结果。"""

    @property
    def name(self) -> str:
        return "query_metric"

    @property
    def label(self) -> str:
        return "data_analysis"

    @property
    def description(self) -> str:
        return (
            "按业务指标查询数据（契约问数首选工具）：接收结构化查询意图"
            "（指标/维度/时间/过滤/排序/limit），自动完成口径对齐、行权限注入、"
            "门禁校验与确定性 SQL 执行。metrics 必须先用 resolve_metrics 工具对齐后的"
            "语义层逻辑名（指标歧义/澄清已在该工具内完成）；本工具不再做指标消歧。"
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "intent": {
                    "type": "object",
                    "description": (
                        "查询意图：{intentType: query|compare, metrics: [指标名], "
                        "dimensions: [维度名], time: {preset|start/end, grain}, filters: "
                        "[{field, op, values}], order: [{field, dir}], limit, compare, having}。"
                        "metrics 必须是 resolve_metrics 对齐后的语义层逻辑名（未对齐的口语名会被引擎拒绝）；"
                        "追问（那华南呢/换成今年）只携带变化槽位，未携带槽位自动继承会话基线契约"
                    ),
                },
                "claims": {
                    "type": "array",
                    "description": (
                        "数值断言（可选，报告引用数字前建议提供）："
                        "[{id, metric: 指标名或列别名, type: total|share|delta|growth, "
                        "value: 自报数值, filter: {column: 维度名, values: [...]}, period: current|previous}]。"
                        "平台用结果集重算核对（total=加总/可加性, share=占比/份额归一, "
                        "delta|growth=两期变化自洽），自报 verified 无效；"
                        "未通过的数字不得写入结论"
                    ),
                },
            },
            "required": ["intent"],
        }

    async def execute(
        self,
        params: dict,
        signal: asyncio.Event | None = None,
        session_state: RuntimeSessionState | None = None,
    ) -> ToolResult:
        # ── 1. 调用一步用例：intent 解析校验 → 编译（全门禁）→ 列口径推导 → 执行 ──
        # 数据源/追问契约 id 不向模型开放（见模块 docstring），误传参数服务层忽略。
        try:
            outcome = await run_query_metric(params, session_state)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("query_metric 执行异常: {}\n{}", exc, traceback.format_exc())
            return ToolResult(success=False, message=f"契约问数失败: {exc}")

        # ── 2. 结果转化：disabled / 门禁拒绝 / 执行失败 / 成功四种形态 ──
        if outcome.disabled:
            return ToolResult(
                success=False,
                message=outcome.disabled_message or "契约问数未启用（config.qa.enabled=false）。",
            )
        if outcome.error is not None:
            compile_result = outcome.compile
            return _error_result(
                outcome.error,
                contract_id=compile_result.contract_id if compile_result else 0,
                status=compile_result.status if compile_result else "",
            )
        if outcome.compile is None or outcome.execution is None or not outcome.execution.ok:
            message = outcome.execution.message if outcome.execution else "契约执行失败"
            return ToolResult(success=False, message=message)

        return self._success_result(outcome)

    def _success_result(self, outcome: Any) -> ToolResult:
        """成功形态包装：结果预览 + 结构化透出（trace/观测用 extras）。"""
        compile_result = outcome.compile
        execution = outcome.execution
        rows = execution.rows
        preview = rows[:MAX_PREVIEW]
        reuse_tag = (
            f"，追问复用基线契约 #{compile_result.reused_contract_id}" if compile_result.reused_contract_id else ""
        )
        output = (
            f"查询完成（契约 id={compile_result.contract_id}{reuse_tag}，门禁通过，行权限已注入）。\n"
            f"指标 {compile_result.metrics_count} 个 / 维度 {compile_result.dimensions_count} 个，"
            f"共 {execution.row_count} 行:\n" + format_rows(preview)
        )
        if execution.truncated:
            rest = int(execution.other_bucket.get("group_count") or 0)
            output += f"\n⚠️ 结果超过展示上限已截断：其余 {rest} 组未展示（见 otherBucket 聚合）"
        if compile_result.followup_notes:
            output += f"\n追问继承: {'；'.join(compile_result.followup_notes)}"
        if execution.message:
            output += f"\n⚠️ {execution.message}"

        data: dict[str, Any] = {
            "contract_id": compile_result.contract_id,
            "row_count": execution.row_count,
            "rows": preview,
            "fingerprint": execution.fingerprint,
            "time_range": compile_result.time_range,
            "tables": compile_result.tables,
            "warnings": compile_result.warnings,
        }
        if execution.truncated:
            data["truncated"] = True
            data["other_bucket"] = execution.other_bucket
            data["total_groups"] = execution.total_groups
        if execution.sanity is not None and not execution.sanity.ok:
            # 结构化透出 G12 违规明细（供上层生成"结果不可信"卡片）
            data["sanity_violations"] = execution.sanity.violations
        if execution.derived_check is not None and execution.derived_check.violations:
            data["derived_violations"] = execution.derived_check.violations
        if execution.claims:
            data["claims"] = execution.claims
        return ToolResult(success=True, data=output, extras=data)
