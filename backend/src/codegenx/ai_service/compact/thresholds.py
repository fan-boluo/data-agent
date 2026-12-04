"""
Token thresholds and auto-compact gate.

Production numbers (for reference):
  Model context window:         200,000 tokens  (Claude Sonnet)
  Reserved for compact output:   20,000 tokens  (MAX_OUTPUT_TOKENS_FOR_SUMMARY)
  effectiveContextWindow:       180,000 tokens
  AUTOCOMPACT_BUFFER_TOKENS:     13,000 tokens
  Trigger threshold:            167,000 tokens  (effectiveWindow − buffer)
  WARNING_THRESHOLD_BUFFER:      20,000 tokens
  Manual compact buffer:          3,000 tokens

Here we scale to the mock LLM so compaction triggers in short demo sessions.
Set COMPACT_CONTEXT_WINDOW to a larger value for a real deployment.
"""

from __future__ import annotations

# ── Context window configuration ──────────────────────────────────────────────
from codegenx.ai_service.utils.config import config
from codegenx.ai_service.utils.context_utils import rough_tokens as estimate_tokens
from shared import log

# Mock: small so compaction triggers quickly.
# Real deployment: set this to your model's context window (e.g. 200_000).

COMPACT_CONTEXT_WINDOW = config.get_agent().context_max_tokens or 8000

# 压缩摘要的大小
MAX_OUTPUT_TOKENS_FOR_SUMMARY = min(500, COMPACT_CONTEXT_WINDOW // 8)

# 去掉摘要后的可用空间
EFFECTIVE_CONTEXT_WINDOW = COMPACT_CONTEXT_WINDOW - MAX_OUTPUT_TOKENS_FOR_SUMMARY

# Headroom before the hard limit where auto-compact fires
AUTOCOMPACT_BUFFER_TOKENS = max(200, EFFECTIVE_CONTEXT_WINDOW // 12)

# Warning / error UI thresholds (for the status-line display)
WARNING_THRESHOLD_BUFFER = max(300, EFFECTIVE_CONTEXT_WINDOW // 8)
ERROR_THRESHOLD_BUFFER = WARNING_THRESHOLD_BUFFER

# 拒绝新查询阈值，超过此值需要手动压缩
MANUAL_COMPACT_BUFFER = max(100, EFFECTIVE_CONTEXT_WINDOW // 30)

# 实际压缩触发的阈值
AUTOCOMPACT_THRESHOLD = EFFECTIVE_CONTEXT_WINDOW - AUTOCOMPACT_BUFFER_TOKENS


# ── Threshold queries ──────────────────────────────────────────────────────────


def should_auto_compact(messages: list[dict], *, threshold: int | None = None) -> bool:
    """
    True when the context is above the auto-compact trigger threshold.

    threshold 由统一预算器按 agent 窗口算出（token_budget 的消息预算）；
    缺省沿用全局默认窗口阈值，兼容旧调用方。
    """
    estimate_token = estimate_tokens(messages)
    limit = AUTOCOMPACT_THRESHOLD if threshold is None else max(0, int(threshold))
    log.debug("estimate_token: {} AUTOCOMPACT_THRESHOLD:{}", estimate_token, limit)
    return estimate_token >= limit


def calculate_warning_state(messages: list[dict]) -> dict:
    """
    Return a status dict for the UI status-line (mirrors calculateTokenWarningState).

    Keys:
      tokens_used          int
      percent_left         int   (0-100)
      is_above_warning     bool
      is_above_error       bool
      is_above_threshold   bool
      is_at_blocking_limit bool
    """
    used = estimate_tokens(messages)
    threshold = AUTOCOMPACT_THRESHOLD
    effective = EFFECTIVE_CONTEXT_WINDOW

    percent_left = max(0, round((threshold - used) / threshold * 100))
    warning_at = effective - WARNING_THRESHOLD_BUFFER
    error_at = effective - ERROR_THRESHOLD_BUFFER
    block_at = effective - MANUAL_COMPACT_BUFFER

    return {
        "tokens_used": used,
        "percent_left": percent_left,
        "is_above_warning": used >= warning_at,
        "is_above_error": used >= error_at,
        "is_above_threshold": used >= AUTOCOMPACT_THRESHOLD,
        "is_at_blocking_limit": used >= block_at,
    }
