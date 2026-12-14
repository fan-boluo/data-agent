"""B1 消歧子包：多路召回融合 + LLM listwise rerank + 三档决策 + 澄清卡。

对外只暴露 disambiguate() 用例，纯决策函数供本包子模块与单测直接使用。
"""

from codegenx.ai_service.semantic.retrieval.disambiguate.disambiguate_service import disambiguate

__all__ = ["disambiguate"]
