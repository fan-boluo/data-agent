"""记录内容采集策略：内容开关、递归截断与工具语义载荷归一。"""

from __future__ import annotations

from typing import Any

from codegenx.ai_service.utils.config import config


def clip_payload(value: Any, max_chars: int) -> tuple[Any, bool]:
    """递归截断字符串字段，并返回是否发生截断。"""
    if isinstance(value, str):
        return (value[:max_chars], True) if len(value) > max_chars else (value, False)
    if isinstance(value, list):
        clipped_list: list[Any] = []
        truncated = False
        for item in value:
            clipped, item_truncated = clip_payload(item, max_chars)
            clipped_list.append(clipped)
            truncated = truncated or item_truncated
        return clipped_list, truncated
    if isinstance(value, dict):
        clipped_dict: dict[Any, Any] = {}
        truncated = False
        for key, item in value.items():
            clipped, item_truncated = clip_payload(item, max_chars)
            clipped_dict[key] = clipped
            truncated = truncated or item_truncated
        return clipped_dict, truncated
    return value, False


def build_tool_payload(
    tool_args: dict[str, Any],
    tool_result: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """按内容开关与预览上限生成工具入参与结果，并显式标记截断。"""
    cfg = config.trace
    result = dict(tool_result)
    preview = result.get("rows_preview")
    preview_truncated = isinstance(preview, list) and len(preview) > cfg.rows_preview_limit
    if isinstance(preview, list):
        result["rows_preview"] = preview[: cfg.rows_preview_limit]
    if not cfg.capture_content:
        result_payload: dict[str, Any] = {"_content_captured": False}
        if "row_count" in result:
            result_payload["row_count"] = result["row_count"]
        return {"_content_captured": False}, result_payload
    clipped_args, args_truncated = clip_payload(tool_args, cfg.payload_max_chars)
    clipped_result, result_truncated = clip_payload(result, cfg.payload_max_chars)
    if args_truncated:
        clipped_args["_truncated"] = True
    if result_truncated or preview_truncated:
        clipped_result["_truncated"] = True
    return clipped_args, clipped_result
