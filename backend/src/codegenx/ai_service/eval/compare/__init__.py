"""run 对比 domain：跨子包公共用例。
对比两次run的结果，用于评估Agent版本升级后的提升变化。
"""

from codegenx.ai_service.eval.compare.service import compare_runs

__all__ = ["compare_runs"]
