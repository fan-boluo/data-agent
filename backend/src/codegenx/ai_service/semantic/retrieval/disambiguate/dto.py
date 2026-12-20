"""B1 消歧契约：内部决策 + Agent 精简视图 + 两者的转换（docs/问数设计.md §5）。

分两层：
  - 内部：DisambiguationResult / RankItem / ClarificationCard，只在子包内流转，
    承载 s1/s2/delta/rerank 等决策中间量；
  - 对外：MetricResolution / MetricEvidence，由用例层经 DisambiguationResult.to_resolution()
    产出，给 agent 看直观结论与精简证据，不泄漏中间量。

候选统一复用检索读侧 MetricHit（retrieval.dto），本模块不定义平行候选类，
也不外泄 ORM 实体。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from codegenx.ai_service.semantic.retrieval.dto import MetricHit

if TYPE_CHECKING:
    from codegenx.ai_service.agent_runtime.hitl import AskPayload


class DecisionTier(StrEnum):
    """三档消歧决策（设计 §5.2）。"""

    DIRECT = "direct"  # s1 高且 Δ 大：直接答 + 口径卡
    DEFAULT_PARALLEL = "default_parallel"  # 同族、差异可默认：默认口径 + 并行算第二口径
    CLARIFY = "clarify"  # 灰区 / Δ 极小 / s1 低：澄清一次


@dataclass(frozen=True)
class RankItem:
    """rerank 输出：单个候选的置信度与理由（只排序，不出 SQL）。"""

    metric_id: str
    confidence: float  # 0~1
    reason: str = ""
    missing_slots: tuple[str, ...] = ()


@dataclass(frozen=True)
class ClarifyOption:
    """澄清卡选项：来自语义层真实候选，问业务不问 ID。"""

    metric_id: str
    label: str  # discriminator 驱动的短问句/业务名
    consequence: str = ""  # 口径后果（默认过滤、分子分母）
    preview: str = ""  # 预览数值（由上层执行后填充，消歧阶段留空）


@dataclass(frozen=True)
class ClarificationCard:
    """澄清卡：≤2 选项 + 必有「都不是」。"""

    question: str
    options: tuple[ClarifyOption, ...]
    allow_none: bool = True  # 固定为 True：「都不是」必须存在
    hint: str = ""

    def to_ask_payload(self, title: str = "指标口径确认") -> AskPayload:
        """按 HITL 交互闸门的固化 payload 格式输出，调用点零格式转换直传。

        延迟导入 agent.hitl：避免语义层 DTO 在模块加载期依赖 agent 层；
        运行期无循环（hitl 不 import semantic）。
        """
        from codegenx.ai_service.agent_runtime.hitl import AskOption, AskPayload

        return AskPayload(
            title=title,
            question=self.question,
            options=tuple(
                AskOption(
                    value=o.metric_id,
                    label=o.label,
                    desc="；".join(x for x in (o.consequence, o.preview) if x),
                )
                for o in self.options
            ),
            allow_input=True,
        )


@dataclass(frozen=True)
class DisambiguationResult:
    """消歧完整结果：决策档位 + 排序候选 + 澄清卡（如需）。

    内部契约：s1/s2/delta/rerank_used/warnings 等决策中间量只在此层流转，
    不直接暴露给 agent——对外一律经 to_resolution() 转成 MetricResolution。
    """

    tier: DecisionTier
    candidates: tuple[RankItem, ...]  # 融合/rerank 后的有序候选
    s1: float = 0.0
    s2: float = 0.0
    delta: float = 0.0
    chosen: MetricHit | None = None  # DIRECT/DEFAULT_PARALLEL 的 top1
    parallel: MetricHit | None = None  # DEFAULT_PARALLEL 的第二口径
    clarification: ClarificationCard | None = None
    alias_exact: bool = False  # 是否命中别名精确置顶
    rerank_used: bool = False  # LLM rerank 是否生效（降级时为 False）
    warnings: tuple[str, ...] = ()
    hits: tuple[MetricHit, ...] = ()  # 候选真实命中：澄清回填 id/label 的唯一来源，禁止伪造

    def _evidence(
        self,
        *,
        via: str,
        chosen_name: str = "",
        reason: str = "",
    ) -> tuple[MetricEvidence, ...]:
        """候选 → 精简证据（≤2 条）：只留逻辑名/判别说明/命中原因。"""
        by_name = {h.name: h for h in self.hits}
        items: list[MetricEvidence] = []
        for rank in self.candidates[:2]:
            if not rank.metric_id:
                continue
            hit = by_name.get(rank.metric_id)
            why = reason or rank.reason or ""
            if chosen_name and rank.metric_id == chosen_name:
                why = (why + " · 已选").strip(" ·")
            items.append(
                MetricEvidence(
                    name=rank.metric_id,
                    label=(hit.discriminator or hit.biz_name) if hit else "",
                    via=via,
                    reason=why,
                )
            )
        if items:
            return tuple(items)
        # 别名多命中无排序理由时，从真实命中兜底
        return tuple(
            MetricEvidence(
                name=h.name,
                label=h.discriminator or h.biz_name,
                via=via,
                reason="已选" if h.name == chosen_name else reason,
            )
            for h in self.hits[:2]
            if h.name
        )

    def to_resolution(
        self,
        query: str,
        *,
        outcome: str,
        chosen_name: str = "",
        note: str = "",
    ) -> MetricResolution:
        """内部决策 → Agent 精简视图（唯一转换口，五种 outcome 共用）。

        用例层只决定「什么结果、选了谁、补充什么说明」；字段映射、命中详情回填、
        证据裁剪全部内聚在此，外部不再自行拼装 MetricResolution。
        """
        via = VIA_ALIAS if self.alias_exact else VIA_HYBRID
        hit = next((h for h in self.hits if h.name == chosen_name), None) if chosen_name else None
        if hit is None and chosen_name and self.chosen and self.chosen.name == chosen_name:
            hit = self.chosen
        if hit is None and outcome in (OUTCOME_RESOLVED, OUTCOME_DEFAULTED):
            hit = self.chosen
        name = chosen_name or (hit.name if hit else "")
        label = (hit.discriminator or hit.biz_name) if hit else ""

        if outcome == OUTCOME_UNREGISTERED:
            return MetricResolution(
                query=query,
                outcome=outcome,
                via=VIA_NONE,
                evidence=self._evidence(via=via, reason="相近"),
                note=note or "语义层无精确登记；若相近候选符合用户意图，可用其逻辑名重试，否则向用户说明",
            )

        extra = ""
        if outcome == OUTCOME_RESOLVED and self.tier == DecisionTier.DEFAULT_PARALLEL and self.parallel:
            extra = f"默认口径 {name}；同族另有口径 {self.parallel.name} 可按需对比"
        evidence = (
            (MetricEvidence(name=name, label=label, via=via, reason="直接命中"),)
            if outcome == OUTCOME_RESOLVED and hit
            else self._evidence(via=via, chosen_name=name)
        )
        return MetricResolution(
            query=query,
            outcome=outcome,
            via=via,
            name=name,
            metric_id=int(hit.id) if hit and hit.id else 0,
            label=label,
            evidence=evidence,
            note="；".join(x for x in (note, extra) if x),
        )


# ── Agent-facing 精简视图 ──────────────────────────────────
# 设计原则：给 LLM 看的判断结论，不泄漏阈值/打分/rerank 状态等决策中间量。
# 一个指标名一条 MetricResolution，outcome 是第一信号，via 说明召回通道，
# evidence 只保留「候选名 + 判别说明 + 来源」用于可解释与回填 intent 证据。

# outcome 取值（字符串常量，避免再定义一层枚举给 LLM）：
#   resolved        直接命中唯一指标（别名精确单命中 / 混合检索高分直出）
#   clarified       命中多个，经用户点选确认后确定
#   defaulted       命中多个但澄清超时，按默认口径出数
#   unregistered    语义层未登记该指标（无候选）
#   needs_rewrite   用户回复「都不是」/自由填写，未命中候选，需 agent 重组问题
OUTCOME_RESOLVED = "resolved"
OUTCOME_CLARIFIED = "clarified"
OUTCOME_DEFAULTED = "defaulted"
OUTCOME_UNREGISTERED = "unregistered"
OUTCOME_NEEDS_REWRITE = "needs_rewrite"

# via 取值：命中通道
VIA_ALIAS = "alias"  # 别名/biz_name/synonym 精确命中
VIA_HYBRID = "hybrid"  # 向量+关键词混合召回 + rerank
VIA_NONE = "none"  # 未命中


@dataclass(frozen=True)
class MetricEvidence:
    """单条检索证据：候选指标的可解释说明（给 agent/用户看，足够判断即可）。"""

    name: str  # 语义层逻辑名（可回填 intent.metrics）
    label: str = ""  # 业务名 / 判别说明
    via: str = VIA_HYBRID  # alias / hybrid
    reason: str = ""  # 别名精确命中 / 口径差异（默认过滤、度量表达式）

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "label": self.label, "via": self.via, "reason": self.reason}


@dataclass(frozen=True)
class MetricResolution:
    """单个指标名的消歧结论：agent 拿到即可填 intent，无需再读内部决策。"""

    query: str  # agent 原始输入的指标名
    outcome: str  # resolved / clarified / defaulted / unregistered / needs_rewrite
    via: str = VIA_NONE  # alias / hybrid / none
    name: str = ""  # 确定的语义层逻辑名（回填 intent.metrics）
    metric_id: int = 0  # 语义层指标 id（回填 intent 证据，供 G2 复核）
    label: str = ""  # 业务名 / 判别说明
    evidence: tuple[MetricEvidence, ...] = ()  # 检索证据（最多 2 条）
    note: str = ""  # 一句话结论 / 澄清说明

    @property
    def ok(self) -> bool:
        """可直接用于编译（有确定逻辑名）。"""
        return bool(self.name) and self.outcome in (OUTCOME_RESOLVED, OUTCOME_CLARIFIED, OUTCOME_DEFAULTED)

    def to_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "outcome": self.outcome,
            "via": self.via,
            "name": self.name,
            "metricId": self.metric_id,
            "label": self.label,
            "evidence": [e.to_dict() for e in self.evidence],
            "note": self.note,
        }

    def to_text(self) -> str:
        """一屏可读的单行结论：结果 + 通道 + 证据，供 LLM 直接消费。"""
        if self.outcome == OUTCOME_UNREGISTERED:
            head = f"「{self.query}」→ 语义层未登记"
            if self.evidence:
                near = " / ".join(e.name for e in self.evidence)
                return f"{head}；相近指标: {near}（请据此重新表述或向用户说明）"
            return f"{head}（无可引证候，请向用户说明或询问换指标）"
        if self.outcome == OUTCOME_NEEDS_REWRITE:
            return f"「{self.query}」→ {self.note or '用户未选中候选，请结合回复重新表述指标'}"

        via_text = "别名精确" if self.via == VIA_ALIAS else "混合检索" if self.via == VIA_HYBRID else "检索"
        outcome_text = {
            OUTCOME_RESOLVED: "直接命中",
            OUTCOME_CLARIFIED: "用户澄清后确定",
            OUTCOME_DEFAULTED: "澄清超时，按默认口径",
        }.get(self.outcome, self.outcome)
        head = f"「{self.query}」→ [{via_text}·{outcome_text}] {self.name}"
        if self.label:
            head += f"（{self.label}）"
        if self.evidence:
            ev = "；".join(
                f"{e.name}" + (f"[{e.label}]" if e.label else "") + (f" · {e.reason}" if e.reason else "")
                for e in self.evidence
            )
            head += f"\n  证据: {ev}"
        if self.note:
            head += f"\n  说明: {self.note}"
        return head


def resolutions_to_text(resolutions: tuple[MetricResolution, ...]) -> str:
    """工具返回给 LLM 的整体文本：逐条结论 + 可回填 intent 的提示。"""
    if not resolutions:
        return "（无指标需要消歧）"
    lines = [r.to_text() for r in resolutions]
    usable = [r for r in resolutions if r.ok]
    if usable:
        names = ", ".join(f'"{r.name}"' for r in usable)
        lines.append(f"\n可直接填入 intent.metrics: [{names}]")
    blocked = [r for r in resolutions if not r.ok]
    if blocked:
        lines.append("以下指标未能确定，请勿编造：请按上面提示重新表述或向用户澄清后再查询。")
    return "\n".join(lines)
