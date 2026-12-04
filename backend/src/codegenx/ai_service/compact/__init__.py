"""
bot.backend.compact — context compaction package.

Public API
──────────
Thresholds:
  estimate_tokens(messages)           — rough token count
  should_auto_compact(messages)       — True when above threshold
  calculate_warning_state(messages)   — status-line info dict

Prompt:
  BASE_COMPACT_PROMPT                 — 9-section summarisation prompt
  format_compact_summary(raw)         — strip <analysis>, extract <summary>
  get_compact_user_summary_message(s) — wrap summary as prior-context user turn

Micro-compaction (no LLM):
  microcompact_messages(messages)     — clear oversized tool results

Full compaction:
  CompactionService                   — stateless compaction service（原 CompactionEngine）

Constants:
  COMPACTABLE_TOOLS                   — set of tools whose results are clearable
  CLEARED_MARKER                      — text inserted when a result is cleared
"""

from codegenx.ai_service.compact.budget import (
    BudgetReport,
    enforce_budget_inplace,
)
from codegenx.ai_service.compact.compact import (
    MAX_TOKENS_AFTER,
    MIN_TEXT_MESSAGES,
    CompactionService,
    CompactResult,
    ContextBudgetResult,
)
from codegenx.ai_service.compact.micro import (
    CLEARED_MARKER,
    COMPACTABLE_TOOLS,
    microcompact_messages,
    microcompact_stats,
)
from codegenx.ai_service.compact.prompt import (
    BASE_COMPACT_PROMPT,
    PARTIAL_COMPACT_PROMPT,
    format_compact_summary,
    get_compact_prompt,
    get_compact_user_summary_message,
)
from codegenx.ai_service.compact.thresholds import (
    AUTOCOMPACT_THRESHOLD,
    EFFECTIVE_CONTEXT_WINDOW,
    MAX_OUTPUT_TOKENS_FOR_SUMMARY,
    calculate_warning_state,
    estimate_tokens,
    should_auto_compact,
)

__all__ = [
    # thresholds
    "AUTOCOMPACT_THRESHOLD",
    "EFFECTIVE_CONTEXT_WINDOW",
    "MAX_OUTPUT_TOKENS_FOR_SUMMARY",
    "estimate_tokens",
    "should_auto_compact",
    "calculate_warning_state",
    # prompt
    "BASE_COMPACT_PROMPT",
    "PARTIAL_COMPACT_PROMPT",
    "format_compact_summary",
    "get_compact_prompt",
    "get_compact_user_summary_message",
    # micro
    "COMPACTABLE_TOOLS",
    "CLEARED_MARKER",
    "microcompact_messages",
    "microcompact_stats",
    # full compaction
    "CompactResult",
    "CompactionService",
    "ContextBudgetResult",
    "MAX_TOKENS_AFTER",
    "MIN_TEXT_MESSAGES",
    # budget（统一预算分配器，排期③）
    "BudgetReport",
    "enforce_budget_inplace",
]
