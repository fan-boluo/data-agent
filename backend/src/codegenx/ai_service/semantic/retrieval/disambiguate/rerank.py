"""B1 LLM listwise rerank：只排序不出 SQL，失败降级为召回序（docs/问数设计.md §5.1）。

韧性/模型链统一走 llm.resilience.resilient_invoke；本模块不自带重试与熔断。
候选卡片带 discriminator、分子分母（expression）、示例进 prompt，输出 metric_id + 置信度
+ 判别依据 + 缺失槽位——**只排序，不出 SQL**。LLM 不可用/解析失败时由调用方降级。
"""

from __future__ import annotations

import json
import re
from typing import Any

from codegenx.ai_service.semantic.retrieval.disambiguate.dto import RankItem
from codegenx.ai_service.semantic.retrieval.dto import MetricHit
from shared import log

# 从可能带 ```json 围栏 / 前后噪音的模型输出里截取 JSON 数组
_JSON_ARRAY_RE = re.compile(r"\[[\s\S]*\]")

RERANK_SYSTEM_PROMPT = """你是问数系统的指标消歧排序器。任务：根据用户问题，对候选指标按「用户实际想问的口径」排序。
硬性约束：
1. 只输出排序结果，禁止生成 SQL、禁止改写或合并指标口径；
2. metric_id 必须原样取自给定候选项，不得编造；
3. 结合「判别说明」「口径度量」「典型问法」判断，不要只看名称相似；
4. 若有候选同时符合，按更贴近用户用词的一项排前，另一项保留在列表中。
输出严格 JSON 数组，每项字段：metric_id（字符串）、confidence（0~1 数字）、reason（简短依据）、missing_slots（缺失槽位字符串数组）。只输出 JSON，不要解释。"""


def build_rerank_messages(question: str, candidates: list[MetricHit]) -> list[dict[str, str]]:
    """组装 listwise rerank 的 system/user 消息；候选卡片逐条列出判别素材。"""
    lines = [f"用户问题：{question}", "候选指标："]
    for idx, c in enumerate(candidates, 1):
        expr = c.expression or {}
        measure = f"{expr.get('aggregator', '')}({expr.get('field', '')})" if expr else ""
        lines.append(
            f"[{idx}] metric_id={c.name} | 业务名={c.display_name} | 状态={c.status}"
        )
        if c.definition:
            lines.append(f"    口径：{c.definition}")
        if measure:
            lines.append(f"    度量：{measure}")
        if c.default_filters:
            lines.append(f"    默认过滤：{c.default_filters}")
        if c.discriminator:
            lines.append(f"    判别说明：{c.discriminator}")
        if c.examples:
            lines.append(f"    典型问法：{' / '.join(c.examples[:3])}")
        if c.family_id:
            lines.append(f"    指标族：{c.family_id}")
    return [
        {"role": "system", "content": RERANK_SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(lines)},
    ]


def parse_rerank_content(content: str) -> list[dict[str, Any]]:
    """解析模型输出为 dict 列表；失败返回空列表由上层降级。"""
    text = (content or "").strip()
    if not text:
        return []
    match = _JSON_ARRAY_RE.search(text)
    if not match:
        return []
    try:
        data = json.loads(match.group(0))
    except (ValueError, TypeError):
        return []
    return [x for x in data if isinstance(x, dict)]


async def llm_rerank(
    question: str,
    candidates: list[MetricHit],
    *,
    chain: list[str],
    label: str = "metric-rerank",
    max_tokens: int = 512,
) -> tuple[list[RankItem], bool]:
    """调用 LLM 对候选排序；返回 (排序结果, 是否成功)。任何失败返回 ([], False) 由上层降级。

    模型链解析在调用方完成（本函数缺 chain 即视为不可用，直接降级，不抛异常）。
    """
    if not chain or not candidates:
        return [], False
    messages = build_rerank_messages(question, candidates)
    try:
        from codegenx.ai_service.llm.resilience import resilient_invoke

        resp = await resilient_invoke(messages, chain=chain, label=label, max_tokens=max_tokens, temperature=0.0)
        raw = parse_rerank_content(str(resp.get("content") or ""))
    except Exception as exc:  # LLM 不可用一律降级，不让消歧拖垮问数主链路
        log.warning("metric rerank failed, fallback to recall order: {!r}", exc)
        return [], False

    from codegenx.ai_service.semantic.retrieval.disambiguate.decision import parse_rank_items

    allowed = {c.name for c in candidates}
    items = parse_rank_items(raw, allowed)
    if not items:
        log.warning("metric rerank returned no valid item, fallback to recall order")
        return [], False
    return items, True
