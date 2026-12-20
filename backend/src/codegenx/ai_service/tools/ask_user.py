"""ask_user —— 通用用户交互工具：请求内阻塞等待用户回复（docs/问数设计.md §3.1）。

定位：agent 与用户的标准交互通道——发起一个问题（可带点选项、可允许自由填写），
工具经 UserAskGate 推 AskRequired 事件并阻塞等待，用户回复后以工具结果返回，
agent 继续执行，整个交互闭环在一个请求内完成。
问与答的落史由执行链路自动完成（assistant 消息含工具调用参数、tool result 含
回复文本，ReAct 循环统一回填 chat_messages），本工具不做手工落史。

不只是澄清：指标/维度/时间歧义消解、必填信息询问、执行前确认等一切
「需要用户拍板」的场景都用这一个工具，不按场景另写新工具。

超时/未答返回 answered=False，agent 基于已有信息继续并在答复中标注默认假设；
用户停止请求随 stop_signal 终止（TurnStoppedError 由工具执行器统一处理）。
"""

import asyncio
from typing import Any

from codegenx.ai_service.agent_runtime.hitl import AskOption, AskPayload, get_ask_gate
from codegenx.ai_service.tools.base import BaseTool, ToolResult
from db.postgres.dataset_catalog import resolve as dataset_resolve

# 点选项边界：0 个 = 纯提问等自由填写；太多用户读不完
_MIN_OPTIONS, _MAX_OPTIONS = 1, 4


class AskUserTool(BaseTool):
    """用户交互卡：向用户发起问题并阻塞等待回复（点选或自由填写，同请求内恢复）。"""

    @property
    def name(self) -> str:
        return "ask_user"

    @property
    def label(self) -> str:
        return "data_analysis"

    @property
    def description(self) -> str:
        return (
            "与用户交互的通用工具（阻塞，回复直接返回）：发起一个问题等待用户拍板，"
            "支持 1-4 个点选项和自由填写。适用于：指标/维度/时间/过滤值歧义"
            "（query_metric 可澄清错误带 candidates）、召回多候选无法唯一确定、"
            "必填槽位缺失、执行前需确认等场景。用户回复后按其选择继续；"
            "超时未回复则基于已有信息继续并在答复中标注默认假设。禁止在候选未定时自行猜测。"
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "question": {
                    "type": "string",
                    "description": "问题（一句话说明为什么需要用户拍板，如「这个问题涉及多个指标，请确认要查哪个」）",
                },
                "options": {
                    "type": "array",
                    "description": "点选项（1-4 个，可省略 = 纯提问等自由填写）：[{label: 选项名, desc: 差异一句话}]",
                    "items": {
                        "type": "object",
                        "properties": {
                            "label": {"type": "string", "description": "选项名（语义层登记的逻辑名或候选值）"},
                            "desc": {
                                "type": "string",
                                "description": "口径/含义差异一句话（分子分母/统计口径/时间范围等）",
                            },
                        },
                        "required": ["label"],
                    },
                },
                "allow_input": {
                    "type": "boolean",
                    "description": "是否允许用户自由填写文本（默认 true；false 则只能点选）",
                },
            },
            "required": ["question"],
        }

    async def execute(
        self,
        params: dict,
        signal: asyncio.Event | None = None,
        session_state: Any = None,
    ) -> ToolResult:
        question = str(params.get("question") or "").strip()
        if not question:
            return ToolResult(success=False, message="question 不能为空")

        raw_options = params.get("options") or []
        if not isinstance(raw_options, list) or len(raw_options) > _MAX_OPTIONS:
            return ToolResult(success=False, message=f"options 需要 0-{_MAX_OPTIONS} 个（省略 = 纯提问）")

        # 规范化选项：label 必填去重，desc 截断，value 缺省=label（回传通道按 value 匹配）
        options: list[dict[str, str]] = []
        seen: set[str] = set()
        for opt in raw_options:
            label = str((opt or {}).get("label") or "").strip()
            if not label or label in seen:
                continue
            seen.add(label)
            options.append(
                {
                    "label": label,
                    "desc": str((opt or {}).get("desc") or "").strip()[:200],
                    "value": label,
                }
            )
        if options and len(options) < _MIN_OPTIONS:
            return ToolResult(success=False, message="有效候选不足（label 重复或为空）")

        # 自由填写开关：默认允许（通用交互）；没有点选项时必须允许，否则用户无路可走
        allow_input = True if params.get("allow_input") is None else bool(params.get("allow_input"))
        if not options and not allow_input:
            return ToolResult(success=False, message="没有点选项时必须 allow_input=true（否则用户无法回复）")

        if session_state is None:
            return ToolResult(success=False, message="用户交互需要会话上下文")

        payload = AskPayload(
            question=question,
            options=tuple(AskOption(value=o["value"], label=o["label"], desc=o["desc"]) for o in options),
            allow_input=allow_input,
        )
        reply = await get_ask_gate().request(session_state, payload)

        if reply.answered:
            selected_label = next((o["label"] for o in options if o["value"] == reply.value), "")
            # 用户点选公共数据集时回写本轮请求的 current_ds：
            # 问数契约编译按会话数据集回落（sess.db_name），不回写会再次报"未选择数据集"。
            reply_value = str(reply.value or "").strip()
            dataset_note = ""
            dataset = dataset_resolve(reply_value) if reply_value else None
            if dataset is not None:
                request_obj = getattr(session_state, "request", None)
                if request_obj is not None:
                    try:
                        request_obj.current_ds = dataset
                        dataset_note = "（已切换当前数据集）"
                    except Exception:  # noqa: BLE001 - 回写失败不阻断交互（agent 可再次反问）
                        pass
            return ToolResult(
                success=True,
                data=(f"用户回复：{selected_label or reply_value}{dataset_note}。请按该回复继续执行。"),
                extras={"answered": True, "value": reply_value, "selected_label": selected_label, "options": options},
            )
        return ToolResult(
            success=True,
            data=(
                f"未获得用户回复（{reply.reason}）。请基于已有信息继续执行，"
                "并在答复中说明该处采用了默认假设；不要再次发起询问。"
            ),
            extras={"answered": False, "reason": reply.reason},
        )
