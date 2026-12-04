"""span 句柄：单 span 的父级解析、内容裁剪、状态维护与收口。"""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime
from typing import Any

from codegenx.ai_service.trace.spans.dto import SpanDTO
from codegenx.ai_service.utils.config import config

from .context import (
    TurnBinding,
    get_current_agent,
    get_current_parent,
    pop_agent,
    pop_parent,
    push_agent,
    push_parent,
)
from .payload import clip_payload
from .turn_buffer import TurnBuffer


class SpanHandler:
    """with 块内补写输出、属性与状态；退出时计算耗时并返回待结算 span。"""

    __slots__ = ("span", "_started_monotonic", "_closed", "_parent_token", "_agent_token")

    def __init__(self, span: SpanDTO | None, *, op_type: str = "") -> None:
        self.span = span
        self._closed = False
        self._started_monotonic = time.monotonic()
        self._parent_token = push_parent(span.span_id) if span is not None else None
        self._agent_token = push_agent(span.name) if span is not None and op_type == "agent" else None

    @classmethod
    def start(
        cls,
        buffer: TurnBuffer,
        binding: TurnBinding,
        *,
        op_type: str,
        name: str,
        root: bool = False,
        attributes: dict[str, Any] | None = None,
        input_data: Any = None,
    ) -> SpanHandler:
        """按当前 parent 栈创建 span，并压入自身的 parent/agent 上下文。"""
        cfg = config.trace
        parent = binding.turn_span_id if root else (get_current_parent() or binding.turn_span_id)
        span_attributes = dict(attributes or {})
        captured: Any = None
        if input_data is not None:
            if cfg.capture_content:
                captured, truncated = clip_payload(input_data, cfg.payload_max_chars)
                if truncated:
                    span_attributes["input_truncated"] = True
            else:
                span_attributes["input_captured"] = False
        span = SpanDTO(
            span_id=uuid.uuid4().hex,
            trace_id=buffer.trace_id,
            parent_span_id=parent,
            session_id=buffer.session_id,
            turn_id=buffer.turn_id,
            op_type=op_type,
            name=name,
            agent=get_current_agent() or (name if op_type == "agent" else ""),
            seq=buffer.next_seq(),
            started_at=datetime.now(UTC),
            input=captured,
            attributes=span_attributes,
        )
        return cls(span, op_type=op_type)

    def set_output(self, output: Any) -> None:
        span = self._live_span()
        if span is None:
            return
        if config.trace.capture_content:
            span.output, truncated = clip_payload(output, config.trace.payload_max_chars)
            if truncated:
                span.attributes["output_truncated"] = True
        else:
            span.output = None
            span.attributes["output_captured"] = False

    def add_attributes(self, attrs: dict[str, Any]) -> None:
        span = self._live_span()
        if span is not None and attrs:
            span.attributes.update(attrs)

    def set_status(self, *, ok: bool, error: str | None = None) -> None:
        span = self._live_span()
        if span is not None:
            span.status = "ok" if ok else "error"
            span.error = (str(error)[:2000] if error else None) if not ok else None

    def discard(self) -> None:
        self.span = None

    def close(self) -> SpanDTO | None:
        """复位上下文并补耗时；返回待结算 span，已丢弃或已关闭返回 None。"""
        if self._closed:
            return None
        self._closed = True
        if self._parent_token is not None:
            pop_parent(self._parent_token)
        if self._agent_token is not None:
            pop_agent(self._agent_token)
        span, self.span = self.span, None
        if span is None:
            return None
        span.duration_ms = round((time.monotonic() - self._started_monotonic) * 1000, 1)
        return span

    def _live_span(self) -> SpanDTO | None:
        return None if self._closed else self.span


# 无绑定/停用时的空句柄，调用方无需判空
NOOP_SPAN = SpanHandler(None)
