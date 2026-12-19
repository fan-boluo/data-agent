"""B1 指标消歧用例：本子包唯一对外入口。

分层：
  - 本层（用例）：别名短路 → 混合召回/融合/rerank → 三档决策 → 用户澄清结算 → DTO 转换；
  - decision / rerank：无 IO 纯决策；
  - clarifier：唯一的 agent 层 IO（HITL 澄清），可注入替换；
  - dto：内部决策与 Agent 精简视图，转换内聚在 DisambiguationResult.to_resolution()。

对外只暴露 resolve_metrics()（批量，单名即长度为 1 的批量）；
需要自定义澄清器（测试 / 特殊渠道）时实例化 MetricDisambiguator。

流程（语义层设计.md §5，每步 fail-fast）：
  1. 问题名去重 → 一次 SQL 别名精确批量匹配（name/biz_name/synonyms 全等，只取 verified）：
     单命中 → DIRECT（命中即用，无 LLM、无融合）；多命中 → CLARIFY（别名冲突必须澄清）；
  2. 未命中别名的问题名并行走混合召回；召回为空 → 未登记（不进编译）；
  3. 融合（fuse_candidates 只调一次：并集去重 + 指标族收族）→ 同时喂 rerank 预览与本地决策；
  4. LLM listwise rerank（候选带 discriminator/分子分母/示例），失败降级为召回序；
  5. 三档决策 → 结算：直出 / HITL 澄清 / 超时默认 / 未登记 → MetricResolution。

接线说明：
  - family_hint：追问场景按会话基线契约的指标族收窄召回，初版留空（fuse 层兼容空值）；
  - preview_fn：澄清卡选项预览数值（按候选口径执行查询后填充），初版不启用，留 None。
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from codegenx.ai_service.semantic.retrieval import retrieval_repo, retrieval_service
from codegenx.ai_service.semantic.retrieval.disambiguate import decision, rerank
from codegenx.ai_service.semantic.retrieval.disambiguate.clarifier import Clarifier, HitlClarifier
from codegenx.ai_service.semantic.retrieval.disambiguate.dto import (
    OUTCOME_CLARIFIED,
    OUTCOME_DEFAULTED,
    OUTCOME_NEEDS_REWRITE,
    OUTCOME_RESOLVED,
    OUTCOME_UNREGISTERED,
    VIA_NONE,
    DecisionTier,
    DisambiguationResult,
    MetricResolution,
    RankItem,
)
from codegenx.ai_service.semantic.retrieval.dto import MetricHit
from codegenx.ai_service.utils.config import config, split_model_chain


class MetricDisambiguator:
    """指标消歧用例：判定 + 澄清结算 + 精简视图转换（无状态，澄清器可替换）。"""

    def __init__(self, clarifier: Clarifier | None = None) -> None:
        self._clarifier = clarifier or HitlClarifier()

    async def resolve(
        self,
        names: list[str],
        *,
        session_state: Any = None,
        datasource: str | None = None,
        schema: str | None = None,
        family_hint: str = "",
        preview_fn: Callable[[MetricHit], str] | None = None,
    ) -> tuple[MetricResolution, ...]:
        """批量指标对齐：一个输入名一条结论，顺序与去重后的输入一致。"""
        uniq = list(dict.fromkeys(str(n or "").strip() for n in names if str(n or "").strip()))
        if not uniq:
            return ()
        decisions = await self._decide(
            uniq, datasource=datasource, schema=schema, family_hint=family_hint, preview_fn=preview_fn
        )
        resolutions: list[MetricResolution] = []
        for name in uniq:
            resolutions.append(
                await self._settle(name, decisions.get(name), session_state=session_state)
            )
        return tuple(resolutions)

    async def _decide(
        self,
        names: list[str],
        *,
        datasource: str | None,
        schema: str | None,
        family_hint: str,
        preview_fn: Callable[[MetricHit], str] | None,
    ) -> dict[str, DisambiguationResult]:
        """判定阶段：别名精确短路 → 未命中者混合召回 / 融合 / rerank → 三档决策。"""
        dcfg = config.qa.disambiguate
        rerank_enabled = dcfg.enabled and dcfg.rerank_enabled  # 总开关或 rerank 开关关闭都跳过 LLM

        alias_map = await retrieval_repo.search_metrics_alias_batch(names, datasource=datasource, schema=schema)
        results: dict[str, DisambiguationResult] = {}
        pending: list[str] = []
        for name in names:
            hits = alias_map.get(name) or []
            if len(hits) == 1:
                hit = hits[0]
                results[name] = DisambiguationResult(
                    tier=DecisionTier.DIRECT,
                    candidates=(RankItem(metric_id=hit.name, confidence=1.0, reason="别名精确命中"),),
                    s1=1.0,
                    s2=0.0,
                    delta=1.0,
                    chosen=hit,
                    alias_exact=True,
                    hits=(hit,),
                )
            elif len(hits) > 1:
                # 别名冲突必须澄清（语义层设计.md §5.1）：选项即冲突命中，按登记序取前 2
                items = tuple(
                    RankItem(metric_id=h.name, confidence=1.0, reason="别名精确命中（冲突）")
                    for h in hits[:2]
                )
                card = decision.build_clarification_card(items, list(hits), question=name)
                results[name] = DisambiguationResult(
                    tier=DecisionTier.CLARIFY,
                    candidates=items,
                    s1=1.0,
                    s2=0.99,
                    delta=0.01,
                    clarification=card,
                    alias_exact=True,
                    hits=tuple(hits),
                )
            else:
                pending.append(name)

        if not pending:
            return results

        # 混合召回（无别名命中者并行）→ 融合（单次）→ rerank → 三档决策
        hybrid_lists = await asyncio.gather(
            *(retrieval_service.search_metrics(name, datasource=datasource, schema=schema) for name in pending)
        )
        chain = split_model_chain(dcfg.rerank_model, config.get_default_model())

        for name, rows in zip(pending, hybrid_lists, strict=True):
            if not rows:
                # 未登记：无候选可澄清，结算阶段直接报「指标未登记」，不进编译
                results[name] = DisambiguationResult(
                    tier=DecisionTier.CLARIFY,
                    candidates=(),
                    clarification=None,
                    warnings=("混合召回无候选：指标未在语义层登记",),
                )
                continue

            # 融合只调一次：结果同时供 rerank 预览与本地决策
            candidates, family_variants = decision.fuse_candidates(
                {"vector": rows}, family_hint=family_hint
            )
            ranked: list[RankItem] = []
            rerank_used = False
            if rerank_enabled:
                ranked, rerank_used = await rerank.llm_rerank(name, candidates, chain=chain)

            result = decision.disambiguate_local(
                name,
                candidates,
                family_variants=family_variants,
                tau_abs=dcfg.tau_abs,
                tau_delta=dcfg.tau_delta,
                tau_ask=dcfg.tau_ask,
                rerank=ranked if rerank_used else None,
                rerank_used=rerank_used,
                preview_fn=preview_fn,
            )
            if not rerank_used:
                result = replace(result, warnings=result.warnings + ("rerank 降级为召回序",))
            results[name] = result
        return results

    async def _settle(
        self,
        query: str,
        result: DisambiguationResult | None,
        *,
        session_state: Any,
    ) -> MetricResolution:
        """结算阶段：直出 / 未登记 / HITL 澄清 / 超时默认 → Agent 精简视图。"""
        if result is None:
            return MetricResolution(
                query=query,
                outcome=OUTCOME_UNREGISTERED,
                via=VIA_NONE,
                note="语义层未登记该指标",
            )

        # 直接命中（含同族差异可默认）：无需澄清
        if result.tier in (DecisionTier.DIRECT, DecisionTier.DEFAULT_PARALLEL) and result.chosen:
            return result.to_resolution(query, outcome=OUTCOME_RESOLVED, chosen_name=result.chosen.name)

        card = result.clarification
        if not card or not card.options:
            return result.to_resolution(query, outcome=OUTCOME_UNREGISTERED)

        reply = await self._clarifier.clarify(card, session_state)
        option_values = {o.metric_id for o in card.options}
        if reply.answered and reply.value in option_values:
            return result.to_resolution(
                query,
                outcome=OUTCOME_CLARIFIED,
                chosen_name=reply.value,
                note="用户从候选中确认口径",
            )
        if reply.answered:
            # 自由填写 / 「都不是」：候选未命中，交回 agent 结合回复重组问题
            return result.to_resolution(
                query,
                outcome=OUTCOME_NEEDS_REWRITE,
                note=f"用户回复「{reply.value}」未命中候选，请结合该回复重新表述指标",
            )

        # 超时 / 未答：按默认口径（首个候选）确定（设计 §5.2）
        fallback = result.chosen.name if result.chosen else card.options[0].metric_id
        if not fallback:
            return result.to_resolution(query, outcome=OUTCOME_UNREGISTERED)
        return result.to_resolution(
            query,
            outcome=OUTCOME_DEFAULTED,
            chosen_name=fallback,
            note="澄清超时，已按默认口径（首个候选）确定",
        )


_default_disambiguator = MetricDisambiguator()


async def resolve_metrics(
    names: list[str],
    *,
    session_state: Any = None,
    datasource: str | None = None,
    schema: str | None = None,
    family_hint: str = "",
    preview_fn: Callable[[MetricHit], str] | None = None,
) -> tuple[MetricResolution, ...]:
    """指标对齐唯一入口：批量指标名 → 逐条 Agent 精简结论（含通道与证据）。"""
    return await _default_disambiguator.resolve(
        names,
        session_state=session_state,
        datasource=datasource,
        schema=schema,
        family_hint=family_hint,
        preview_fn=preview_fn,
    )
