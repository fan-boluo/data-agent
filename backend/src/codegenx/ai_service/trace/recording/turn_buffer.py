"""单条 trace 的内存记录：运行中快照、turn span、子 span 与聚合指标。"""

from __future__ import annotations

import time
from contextvars import Token
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from codegenx.ai_service.trace.spans.dto import SpanDTO, TraceDTO

if TYPE_CHECKING:
    from .writer import TraceWriter


class TurnBuffer:
    """一个 turn（或一条后台链路）的记录单元，收口时生成终态快照并交写入器。"""

    def __init__(self, trace_row: TraceDTO, turn_span: SpanDTO) -> None:
        self.trace_row = trace_row
        self.turn_span = turn_span
        self.spans: list[SpanDTO] = []
        self.errors: list[str] = []
        self.binding_token: Token | None = None
        self.max_context_usage = 0.0
        self._seq = 0
        self._started_monotonic = time.monotonic()
        self._finished = False

    @property
    def trace_id(self) -> str:
        return self.trace_row.trace_id

    @property
    def session_id(self) -> str:
        return self.trace_row.session_id

    @property
    def turn_id(self) -> str:
        return self.turn_span.turn_id or ""

    @property
    def app_id(self) -> str:
        return self.trace_row.app_id

    def next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def append(self, span: SpanDTO) -> None:
        self.spans.append(span)

    def track_error(self, error: str) -> None:
        self.errors.append(error[:2000])

    def track_context_usage(self, usage: float) -> None:
        self.max_context_usage = max(self.max_context_usage, usage)

    def add_tags(self, tags: dict[str, Any]) -> None:
        self.trace_row.tags.update(tags)

    def finish(self, *, status: str, error: str = "", finished_at: float | None = None) -> float:
        """生成终态快照并返回耗时毫秒；重复收口直接返回 0。"""
        if self._finished:
            return 0.0
        self._finished = True
        duration = round(max(0.0, time.monotonic() - self._started_monotonic) * 1000, 1)
        prompt_tokens, completion_tokens, model, tool_calls = self._derive_usage()
        tags = dict(self.trace_row.tags)
        tags.update({"tool_calls": tool_calls, "context_usage": round(self.max_context_usage, 4)})
        self.trace_row = replace(
            self.trace_row,
            status=status,
            error=error or None,
            total_tokens=prompt_tokens + completion_tokens,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            model=model,
            duration_ms=duration,
            ended_at=datetime.fromtimestamp(
                finished_at or time.time(),
                tz=UTC,
            ),
            tags=tags,
        )
        self.turn_span.duration_ms = duration
        self.turn_span.status = status
        self.turn_span.error = error or None
        if self.errors:
            self.turn_span.attributes["errors"] = self.errors
        return duration

    def settle(self, writer: TraceWriter) -> None:
        """根 trace、turn span 与已闭合子 span 统一入队。"""
        writer.enqueue_trace(self.trace_row)
        writer.enqueue_span(self.turn_span)
        for span in self.spans:
            writer.enqueue_span(span)

    def _derive_usage(self) -> tuple[int, int, str, int]:
        """turn 聚合统一从 llm/tool span 派生。"""
        prompt_tokens = completion_tokens = tool_calls = 0
        model_counts: dict[str, int] = {}
        for span in self.spans:
            if span.op_type == "llm":
                attributes = span.attributes
                prompt_tokens += int(attributes.get("prompt_tokens") or 0)
                completion_tokens += int(attributes.get("completion_tokens") or 0)
                model = str(attributes.get("model") or "unknown")
                model_counts[model] = model_counts.get(model, 0) + 1
            elif span.op_type in ("tool", "retrieval"):
                tool_calls += 1
        model = max(model_counts, key=lambda item: model_counts[item]) if model_counts else ""
        return prompt_tokens, completion_tokens, model, tool_calls
