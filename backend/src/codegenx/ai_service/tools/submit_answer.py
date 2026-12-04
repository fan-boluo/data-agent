"""提交答案工具：评测提交制收尾（LiveSQLBench submit 模式）。

最终答案不通过普通文本回复，而是显式调用本工具提交，评测只以提交内容为准：
  - SQL 题：sql 参数传最终答案 SQL；
  - 文本题：answer 参数传最终回答文本。
执行时不查库、不做任何计算，入参由 hook 落 telemetry.tool_semantics，
评分器（eval/scorer.py）据此取唯一判对对象；生产对话不强制使用。
"""

from __future__ import annotations

import asyncio
from typing import Any

from codegenx.ai_service.tools.base import BaseTool, ToolResult
from shared import log


class SubmitAnswerTool(BaseTool):
    @property
    def name(self) -> str:
        return "submit_answer"

    @property
    def label(self) -> str:
        return "data_analysis"

    @property
    def description(self) -> str:
        return (
            "提交最终答案（评测模式必须以此收尾）。SQL 题传 sql 参数（最终答案 SQL，"
            "单条完整可执行）；文本题传 answer 参数（最终回答文本）。提交后评测以此为准，"
            "请确认无误后再提交。"
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "sql": {
                    "type": "string",
                    "description": "SQL 题的最终答案 SQL（单条完整可执行，与 answer 二选一）",
                },
                "answer": {
                    "type": "string",
                    "description": "文本题的最终回答文本（与 sql 二选一）",
                },
            },
            "required": [],
        }

    async def execute(
        self,
        params: dict,
        signal: asyncio.Event | None = None,
    ) -> ToolResult:
        sql = str(params.get("sql") or "").strip()
        answer = str(params.get("answer") or "").strip()
        if bool(sql) == bool(answer):  # 两者都缺或都传 → 拒绝，让模型改路
            return ToolResult(
                success=False,
                message="submit_answer 需要且只需要一个答案：SQL 题传 sql，文本题传 answer",
            )
        # 不查库、不计算：只确认提交，入参由 tool_semantics hook 落库供评分
        kind = "SQL" if sql else "回答文本"
        log.info("submit_answer 收到提交: kind={} len={}", kind, len(sql or answer))
        return ToolResult(
            success=True,
            data="答案已提交，评测以此为准。",
            render=f"已提交{kind}答案",
        )
