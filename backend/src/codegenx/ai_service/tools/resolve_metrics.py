"""resolve_metrics —— 指标对齐工具壳。

工具层只做三件事：参数校验 → 一次用例调用 → ToolResult 包装。
判定（别名精确 / 混合检索 / 三档决策）、澄清结算、检索证据与 Agent 精简视图
全部归属 codegenx.ai_service.semantic.retrieval.disambiguate 用例层；
本文件不承载任何业务规则，也不做内部决策的结构转换。

数据源不向模型开放：一律取会话选择的数据集（tools.semantic._session_dataset）。
"""

from __future__ import annotations

import asyncio
from typing import Any

from codegenx.ai_service.semantic.retrieval.disambiguate import resolve_metrics
from codegenx.ai_service.semantic.retrieval.disambiguate.dto import resolutions_to_text
from codegenx.ai_service.tools.base import ToolResult
from codegenx.ai_service.tools.semantic import DatasetNotSelectedError, SemanticTool, _session_dataset
from shared import log


class ResolveMetricsTool(SemanticTool):
    @property
    def name(self) -> str:
        return "resolve_metrics"

    @property
    def label(self) -> str:
        return "data_analysis"

    @property
    def description(self) -> str:
        return (
            "把自然语言指标名对齐到语义层确定指标（别名精确 + 多路检索 + 歧义澄清）。"
            "问数前先用它确认指标：直接命中返回可直接使用的逻辑名；命中多个口径时平台"
            "弹澄清卡请用户点选（请求内阻塞，超时按默认口径；用户选「都不是」时请结合回复重试）；"
            "查无登记时返回相近候选供你重新表述。返回带命中通道与检索证据。"
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "metrics": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "待对齐的指标名/业务名/口语说法，可一次传多个",
                }
            },
            "required": ["metrics"],
        }

    async def execute(
        self,
        params: dict,
        signal: asyncio.Event | None = None,
        session_state: Any = None,
    ) -> ToolResult:
        # 工具层只做入参规范化；去重与消歧判定由用例层统一负责
        names = [str(n).strip() for n in (params.get("metrics") or []) if str(n).strip()]
        if not names:
            return ToolResult(success=False, message="metrics 不能为空：请提供要对齐的指标名")

        try:
            dataset = _session_dataset(session_state)
            resolutions = await resolve_metrics(
                names,
                session_state=session_state,
                datasource=dataset.db,
                schema=dataset.schema,
            )
        except DatasetNotSelectedError as exc:
            return ToolResult(success=False, message=str(exc), error_class="dataset_not_selected")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 —— 对齐失败如实告知，不静默放行
            log.warning("resolve_metrics 指标对齐失败: {}", exc)
            return ToolResult(success=False, message=f"指标对齐失败: {exc}")

        resolved = [r for r in resolutions if r.ok]
        return ToolResult(
            success=len(resolved) == len(resolutions),
            data=resolutions_to_text(resolutions),
            render=f"指标对齐 {len(resolved)}/{len(resolutions)} 成功",
            extras={
                "resolutions": [r.to_dict() for r in resolutions],
                "resolved_metrics": [r.name for r in resolved],
            },
        )
