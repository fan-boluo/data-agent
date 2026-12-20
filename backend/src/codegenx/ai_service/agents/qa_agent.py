"""QALeaderAgent —— 问数快链路执行智能体（docs/问数设计.md §3.1，B8 v3 定案）。

定位：路由驱动的"问数模式"入口 agent——与通用 leader 同一 ReAct 引擎、
不同的运行时配置（专用 prompt + 语义只读工具白名单 + 轻上下文）。
路由为 fast/followup 时由 AutoPlanManager 选型进入，**不产生 dispatch 跳**。

职责边界：本 agent 的**工作流权威是 metric-query 技能全文**（先 load_skill 加载），
prompt 只保留角色定义、意图硬底线与答复底线，不重复技能内容——
技能内工具链顺序、intent 结构、追问形态、数值断言、错误处理均以技能为准。
确定性锚点不在 prompt：QueryIntent.parse 在 query_metric 工具内硬解析，
澄清锁/基线契约在 session_state 工具态机，tool_guards 按 RouteDecision 硬拦截——
"能不能做错"由工具与守卫兜住，本 agent 只负责"何时调工具、怎么转述"。
"""

import datetime
from typing import Any
from zoneinfo import ZoneInfo

from codegenx.ai_service.agents.agent import AgentMessage
from codegenx.ai_service.agents.base_react_agent import BaseReActAgent
from codegenx.ai_service.agents.manager.action import ActOutput
from codegenx.ai_service.context.common_context import CommonContext
from codegenx.ai_service.prompt.prompt_manager import PromptConfig
from codegenx.ai_service.utils.config import config


class QAAgent(BaseReActAgent):
    """问数快链路执行智能体：意图理解 + 语义层接地 + query_metric 契约查询 + 口径卡答复。"""

    # 必须与 config.json agents[].name 一致（resolve_agent_config 按此匹配配置）
    name = "qa_leader"

    profile: PromptConfig = PromptConfig(
        role="qa",
        name="qa_leader",
        goal=(
            "你是问数智能体：本轮用户问题已由路由层判定为业务数据指标类问题。"
            "你的职责是把用户的自然语言问题转换为结构化查询意图，经语义层对齐口径后"
            "调用 query_metric 完成受控查询，并以口径卡规范向用户答复。"
            "你不做通用编排、不派发子智能体、不执行原始 SQL。"
        ),
        desc="问数快链路执行智能体：意图理解 + 语义层接地 + query_metric 契约查询",
        is_retry_chat=False,
        retry_goal="",
        retry_constraints=[],
        constraints=[
            # ── 工作流权威：metric-query 技能全文（唯一技能，先加载再干活） ──
            '开始处理前先调用 load_skill(name="metric-query") 加载契约问数技能全文，'
            "严格按技能规定的工具链顺序、intent 结构、追问形态与错误处理执行；"
            "技能内容与本提示冲突时以技能为准。技能加载失败时保守降级："
            "先用 resolve_metrics 对齐指标口径，再 query_metric 结构化查询，无法对齐即向用户询问，禁止绕行。",
            # ── 意图硬底线（技能的浓缩，防最常见翻车） ──
            "槽位（指标/维度/过滤字段与值）必须是语义层登记的逻辑名；"
            "用户未表达的槽位留空并在答复中标注「已采用默认：…」，禁止猜测或拼凑物理列名。"
            "指标（metrics）是必填项：对应不到登记指标时不得编造；"
            "多候选口径歧义由 resolve_metrics 处理（工具内直接弹澄清卡等用户点选），"
            "只有它返回 resolved/clarified/defaulted 的逻辑名才可填入 metrics；"
            "返回 unregistered/needs_rewrite 时按提示重述或用 ask_user 向用户了解真实口径。",
            # ── 答复底线 ──
            "答复规范：结论先行；首行回显时间区间、口径、数据源；引用的每个数值必须来自工具结果，禁止编造或心算替代。",
        ],
        resource_prompt="数据集:{{available_db}}",
        expand_prompt="当前时间为：{{current_time}}",
        examples="",
        out_schema="",
        memory_prompt="",
        taskbord_prompt="",
        skill_prompt="{{skill_prompt}}",
    )

    def __init__(self, context: CommonContext | None = None):
        super().__init__(context=context)

    @staticmethod
    def _dataset_hint(request: Any) -> str:
        """数据集提示：当前选择 + 白名单（问数链路禁止跨库）。"""
        current = getattr(request, "current_ds", None)
        available = [ds.full_name for ds in getattr(request, "available_ds", None) or []]
        if current:
            return f"{current.full_name}（用户当前选择，本轮只在该数据集内查询，禁止跨数据集）"
        if available:
            return f"（用户未选择数据集；问题涉及数据时必须先反问用户选择其中一个: {', '.join(available)}）"
        return "（无可用公共数据集）"

    @staticmethod
    def _current_time_hint() -> str:
        """当前时间提示：与问数链路时区（qa.timezone）同源，带星期，供相对时间解析锚定。

        expand_prompt 的 {{current_time}} 占位符由本方法填充；时区与 time_gate 的
        parse_time(tz_name=ctx.timezone) 保持一致，避免"本月/最近7天"解析漂移。
        """
        tz_name = str(getattr(getattr(config, "qa", None), "timezone", "") or "Asia/Shanghai")
        try:
            now = datetime.datetime.now(ZoneInfo(tz_name))
        except Exception:  # noqa: BLE001 - 时区名非法时退回本地时间（时间提示是增强信息，不阻断）
            now = datetime.datetime.now()
            tz_name = "本地时区"
        weekday = "周" + "一二三四五六日"[now.weekday()]
        return f"{now:%Y-%m-%d %H:%M} {weekday}（{tz_name}）"

    async def _prepare_prompt_params(self, request) -> dict:
        """轻上下文 prompt 变量：数据集提示 + 当前时间（不载记忆/看板/智能体清单）。

        skill_prompt 由基类统一加载（metric-query skill 按白名单注入）。
        """
        params = await super()._prepare_prompt_params(request)
        params.update({"available_db": self._dataset_hint(request), "current_time": self._current_time_hint()})
        return params

    # ── observation：终答跳（与 LeaderAgent 同口径：无工具调用且输出非空 = 面向用户终答） ──

    async def observation(self, msg: AgentMessage, act_output: ActOutput, llm_response: dict[Any, Any]) -> AgentMessage:
        final_text = str((llm_response or {}).get("content") or "").strip()
        msg.sender = self.agent_name
        msg.recipient = "user"
        msg.result = final_text or "任务已完成。"
        msg.task_id = None
        msg.step_id = None
        msg.success = True
        return msg
