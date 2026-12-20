"""B1 指标消歧子包：判定 → 澄清结算 → Agent 精简视图。

分层（依赖单向向下，retrieval 检索层不感知本子包）：
  - service：用例编排，对外唯一入口 resolve_metrics()；
    需要替换澄清器（测试 / 特殊渠道）时实例化 MetricDisambiguator；
  - decision / rerank：无 IO 纯决策，供本包子模块与单测直接使用；
  - clarifier：唯一的 agent 层 IO（HITL 澄清），可注入替换；
  - dto：内部决策与 Agent 精简视图契约。
"""

from codegenx.ai_service.semantic.retrieval.disambiguate.service import (
    MetricDisambiguator,
    resolve_metrics,
)

__all__ = ["resolve_metrics", "MetricDisambiguator"]
