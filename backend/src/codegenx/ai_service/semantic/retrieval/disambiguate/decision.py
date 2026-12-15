"""B1 纯决策层：多路召回融合 + 指标族收族 + 三档决策 + 澄清卡（语义层设计.md §5.1）。

全部为无 IO 纯函数，便于离线单测与阈值标定（Phase C 用题集扫描替换初值）。
唯一外部输入是召回候选与配置阈值，不触碰 LLM / DB / session。

职责边界：别名精确通道**不进融合**——命中即短路（单命中 DIRECT / 多命中冲突必澄清），
由 disambiguate_service 用例层处理；本层只负责「无别名命中」问题的混合召回融合与决策。
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from codegenx.ai_service.semantic.retrieval.disambiguate.dto import (
    ClarificationCard,
    ClarifyOption,
    DecisionTier,
    DisambiguationResult,
    RankItem,
)
from codegenx.ai_service.semantic.retrieval.dto import MetricHit

# 三档阈值初值（docs/问数设计.md §5.2）：代价非对称，宁可多问，Phase C 用题集标定后收紧。
DEFAULT_TAU_ABS = 0.85  # s1 低于此值 → 信号不足，澄清
DEFAULT_TAU_DELTA = 0.10  # Δ 低于此值 → 头两名难分，澄清
DEFAULT_TAU_ASK = 0.60  # 触发澄清的第二道 s1 门槛（Δ 极小或 s1 低时用）


def fuse_candidates(
    channels: dict[str, list[MetricHit]],
    *,
    family_hint: str = "",
    max_candidates: int = 6,
) -> tuple[list[MetricHit], dict[str, list[MetricHit]]]:
    """多路召回融合：并集去重（同 id 取通道最高分）→ family_hint 过滤 → 指标族收族。

    通道约定（语义层设计.md §5.1）：
      - 别名精确通道不进融合（上游短路直连/冲突澄清）；
      - 混合召回通道：DB 内已完成向量+trigram 归一加权（0-1 相似度语义）；
      - 融合不用 RRF：下游三档决策阈值（tau_*）与 rerank 置信度都基于 0-1 相似度，
        RRF 的 rank 分（1/(k+rank)）与之不可比；RRF 适用「只看序不看分」的场景，
        本设计的序归 rerank 层（LLM 输出 0-1 置信度），融合层只需「并集去重不漏候选」。

    收族（指标族的召回用法，语义层设计.md §5）：同 family_id 的候选只保留最高分为
    **族代表**，其余口径进 family_variants[代表名]（按分序）——召回先收族、族内选口径。

    返回 (族代表候选有序列表, family_variants)。
    """
    merged: dict[int, MetricHit] = {}
    for cands in channels.values():
        for cand in cands:
            prev = merged.get(cand.id)
            if prev is None or cand.score > prev.score:
                merged[cand.id] = cand

    # family_hint 作为**过滤**（非排序）：无 family_id 的候选保留，避免元数据未填时滤空
    if family_hint:
        merged = {
            k: v
            for k, v in merged.items()
            if not v.family_id or v.family_id == family_hint
        }

    ordered = sorted(merged.values(), key=lambda c: (-c.score, c.id))

    # 指标族收族：同族最高分为代表，其余口径挂到代表名下
    reps: list[MetricHit] = []
    fam_rep: dict[str, str] = {}
    variants: dict[str, list[MetricHit]] = {}
    for cand in ordered:
        if cand.family_id and cand.family_id in fam_rep:
            variants.setdefault(fam_rep[cand.family_id], []).append(cand)
        else:
            if cand.family_id:
                fam_rep[cand.family_id] = cand.name
            reps.append(cand)

    reps = reps[:max_candidates]
    # 只保留代表入选后的族变体（代表被截断的族不产出变体）
    keep = {c.name for c in reps}
    variants = {k: v for k, v in variants.items() if k in keep}
    return reps, variants


def rerank_to_rankitems(
    reranked: list[RankItem],
    fallback: list[MetricHit],
) -> tuple[RankItem, ...]:
    """把 rerank（或降级时的召回序）统一成有序 RankItem，并补齐漏项。

    LLM 可能漏列候选；漏项以召回分补到末尾，避免「排序把候选排没了」。
    """
    items: list[RankItem] = []
    seen: set[str] = set()
    for r in reranked:
        if r.metric_id in seen:
            continue
        seen.add(r.metric_id)
        items.append(r)
    for cand in fallback:
        if cand.name not in seen:
            seen.add(cand.name)
            items.append(RankItem(metric_id=cand.name, confidence=cand.score, reason="召回分（rerank 未覆盖）"))
    return tuple(items)


def decide_tier(
    items: tuple[RankItem, ...],
    candidates: list[MetricHit],
    *,
    family_variants: dict[str, list[MetricHit]] | None = None,
    tau_abs: float = DEFAULT_TAU_ABS,
    tau_delta: float = DEFAULT_TAU_DELTA,
    tau_ask: float = DEFAULT_TAU_ASK,
) -> tuple[DecisionTier, float, float, float]:
    """三档决策：返回 (档位, s1, s2, Δ)。纯函数，阈值可标定覆盖。

    规则（设计 §5.2，偏「多问」）：
      - s1 ≥ tau_abs 且 Δ ≥ tau_delta → DIRECT（别名精确命中在用例层短路，不进本函数）；
      - top1 存在同族口径变体（收族命中）且 s1 ≥ tau_ask → DEFAULT_PARALLEL
        （默认口径答 + 并行算族内第二口径）；
      - top1/top2 同族（family_id 相同非空，元数据未收族的兜底）且 s1 ≥ tau_ask → DEFAULT_PARALLEL；
      - 其余（Δ 极小 / s1 低 / 跨族难分）→ CLARIFY。
    """
    if not items:
        return DecisionTier.CLARIFY, 0.0, 0.0, 0.0

    s1 = float(items[0].confidence)
    s2 = float(items[1].confidence) if len(items) > 1 else 0.0
    delta = s1 - s2

    if s1 >= tau_abs and delta >= tau_delta:
        return DecisionTier.DIRECT, s1, s2, delta

    by_name = {c.name: c for c in candidates}
    top = by_name.get(items[0].metric_id)
    second = by_name.get(items[1].metric_id) if len(items) > 1 else None
    if top and s1 >= tau_ask:
        variants = (family_variants or {}).get(top.name) or []
        if variants:
            return DecisionTier.DEFAULT_PARALLEL, s1, s2, delta
        if top.family_id and second and top.family_id == second.family_id:
            return DecisionTier.DEFAULT_PARALLEL, s1, s2, delta

    return DecisionTier.CLARIFY, s1, s2, delta


def build_clarification_card(
    items: tuple[RankItem, ...],
    candidates: list[MetricHit],
    *,
    family_variants: dict[str, list[MetricHit]] | None = None,
    question: str = "",
    max_options: int = 2,
    preview_fn: Callable[[MetricHit], str] | None = None,
) -> ClarificationCard | None:
    """澄清卡：≤2 选项 + 必有「都不是」，问句由 discriminator 驱动。

    - 选项优先「族代表 + 族内第二口径」（同族歧义最常见，discriminator 即为族内判别而设），
      无族变体时退化取 top2 真实候选；
    - 选项 label 优先用 discriminator（业务判别描述），退化用 display_name；
    - consequence 取默认过滤 / 度量表达式，让用户知道选了会差在哪；
    - preview 由上层 preview_fn 填（执行后预览数值），消歧阶段默认留空。
    """
    by_name = {c.name: c for c in candidates}
    top = by_name.get(items[0].metric_id) if items else None
    picked: list[MetricHit] = []
    if top is not None:
        picked.append(top)
    variants = (family_variants or {}).get(top.name, []) if top else []
    if variants and len(picked) < max_options:
        picked.append(variants[0])
    for i in items[1:]:
        if len(picked) >= max_options:
            break
        c = by_name.get(i.metric_id)
        if c and c not in picked:
            picked.append(c)
    if not picked:
        return None

    options = []
    for c in picked:
        consequence_parts: list[str] = []
        if c.default_filters:
            consequence_parts.append(f"口径：{c.default_filters}")
        if c.expression:
            agg = c.expression.get("aggregator", "")
            field = c.expression.get("field", "")
            if agg or field:
                consequence_parts.append(f"度量：{agg}({field})")
        options.append(
            ClarifyOption(
                metric_id=c.name,
                label=c.discriminator or c.display_name,
                consequence="；".join(consequence_parts),
                preview=(preview_fn(c) if preview_fn else ""),
            )
        )

    discriminators = [c.discriminator for c in picked if c.discriminator]
    if discriminators:
        ask = " / ".join(discriminators[:2])
        prompt = f"您说的「{question or '这个指标'}」指的是：{ask}？"
    else:
        names = " 还是 ".join(c.display_name for c in picked)
        prompt = f"您说的「{question or '这个指标'}」是指 {names} 吗？"

    return ClarificationCard(question=prompt, options=tuple(options), allow_none=True, hint="可选「都不是」重新描述")


def disambiguate_local(
    query: str,
    candidates: list[MetricHit],
    *,
    family_variants: dict[str, list[MetricHit]] | None = None,
    tau_abs: float = DEFAULT_TAU_ABS,
    tau_delta: float = DEFAULT_TAU_DELTA,
    tau_ask: float = DEFAULT_TAU_ASK,
    rerank: list[RankItem] | None = None,
    rerank_used: bool = False,
    preview_fn: Callable[[MetricHit], str] | None = None,
) -> DisambiguationResult:
    """本地编排纯函数：排序 → 三档决策 → 澄清卡。LLM 调用与融合由上层完成（fuse 只调一次）。

    入参 candidates 为融合+收族后的族代表列表（fuse_candidates 产出），
    family_variants 为族代表 → 同族其余口径；别名精确通道不进本函数。
    """
    variants = family_variants or {}
    items = rerank_to_rankitems(rerank or [], candidates)
    tier, s1, s2, delta = decide_tier(
        items,
        candidates,
        family_variants=variants,
        tau_abs=tau_abs,
        tau_delta=tau_delta,
        tau_ask=tau_ask,
    )
    by_name = {c.name: c for c in candidates}
    top = by_name.get(items[0].metric_id) if items else None
    # DEFAULT_PARALLEL 的第二口径优先取族内最优变体（同族口径才有并行意义）
    parallel: MetricHit | None = None
    if tier == DecisionTier.DEFAULT_PARALLEL:
        parallel = (variants.get(top.name) or [None])[0] if top else None
        if parallel is None and len(items) > 1:
            parallel = by_name.get(items[1].metric_id)
    card = (
        build_clarification_card(items, candidates, family_variants=variants, question=query, preview_fn=preview_fn)
        if tier == DecisionTier.CLARIFY
        else None
    )
    # 候选真实命中随结果带出：澄清回填 id/label 的唯一来源（族变体可能成为澄清选项）
    all_hits = {c.name: c for c in candidates}
    for group in variants.values():
        for cand in group:
            all_hits.setdefault(cand.name, cand)
    return DisambiguationResult(
        tier=tier,
        candidates=items,
        s1=s1,
        s2=s2,
        delta=delta,
        chosen=top,
        parallel=parallel,
        clarification=card,
        alias_exact=False,
        rerank_used=rerank_used,
        hits=tuple(all_hits.values()),
    )


def group_by_family(candidates: list[MetricHit]) -> dict[str, list[MetricHit]]:
    """按 family_id 归组（空族归入 ''），供同族差异分析与配置覆盖。"""
    groups: dict[str, list[MetricHit]] = defaultdict(list)
    for c in candidates:
        groups[c.family_id].append(c)
    return dict(groups)


def parse_rank_items(raw: Any, allowed: set[str]) -> list[RankItem]:
    """解析 LLM listwise 输出为 RankItem；非法 metric_id 丢弃，confidence 限幅 [0,1]。

    raw 期望为 list[dict]，每项 {metric_id, confidence, reason, missing_slots}。
    非 dict 项与不在 allowed 内的 id 静默忽略（防模型编造指标）。
    """
    if not isinstance(raw, list):
        return []
    items: list[RankItem] = []
    seen: set[str] = set()
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        mid = str(entry.get("metric_id") or "").strip()
        if not mid or mid not in allowed or mid in seen:
            continue
        try:
            conf = float(entry.get("confidence") or 0.0)
        except (TypeError, ValueError):
            conf = 0.0
        conf = min(1.0, max(0.0, conf))
        slots = entry.get("missing_slots") or []
        missing = tuple(str(s).strip() for s in slots if str(s).strip()) if isinstance(slots, list) else ()
        items.append(RankItem(metric_id=mid, confidence=conf, reason=str(entry.get("reason") or ""), missing_slots=missing))
        seen.add(mid)
    return sorted(items, key=lambda r: -r.confidence)
