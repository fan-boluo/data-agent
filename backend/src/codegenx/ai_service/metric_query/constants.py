"""契约层错误协议：统一错误码 + 可澄清/可恢复标记（docs/问答设计.md §2.4、§11.4）。"""

from __future__ import annotations

from enum import StrEnum
from typing import Any


class ErrorCode(StrEnum):
    """契约链路错误码（取值与设计文档 §11.4 一致）。"""

    E_INTENT_INCOMPLETE = "E_INTENT_INCOMPLETE"  # 槽位缺失/数量非法
    E_METRIC_AMBIGUOUS = "E_METRIC_AMBIGUOUS"  # 指标未命中或候选不唯一
    E_DIM_AMBIGUOUS = "E_DIM_AMBIGUOUS"  # 维度/字段未命中或候选不唯一
    E_ROLE_MISMATCH = "E_ROLE_MISMATCH"  # 列角色与用法不符
    E_TIME_UNDEFINED = "E_TIME_UNDEFINED"  # 时间不可确定
    E_DATA_NOT_READY = "E_DATA_NOT_READY"  # 数据未就绪（freshness/分区），附最新可用日期
    E_CALIBER_CONFLICT = "E_CALIBER_CONFLICT"  # 口径冲突（版本/去重键/可比性），阻断说明
    E_VALUE_NOT_IN_DOMAIN = "E_VALUE_NOT_IN_DOMAIN"  # 过滤值不在值域
    E_JOIN_UNVERIFIED = "E_JOIN_UNVERIFIED"  # 缺少已确认 JOIN 路径
    E_PERMISSION_DENIED = "E_PERMISSION_DENIED"  # 权限/白名单拒绝
    E_UNSAFE_SQL = "E_UNSAFE_SQL"  # 注入特征/写操作
    E_UNSUPPORTED = "E_UNSUPPORTED"  # 命中能力矩阵逃生通道
    E_COMPILE_FAILED = "E_COMPILE_FAILED"  # 编译自检失败
    E_SEMANTIC_STALE = "E_SEMANTIC_STALE"  # 指标语义版本变更，契约须重编译


# 可澄清类：模型据此生成澄清卡片，禁止自行猜测（§2.4）
CLARIFIABLE_CODES = frozenset(
    {
        ErrorCode.E_METRIC_AMBIGUOUS,
        ErrorCode.E_DIM_AMBIGUOUS,
        ErrorCode.E_TIME_UNDEFINED,
        ErrorCode.E_VALUE_NOT_IN_DOMAIN,
        ErrorCode.E_JOIN_UNVERIFIED,
    }
)

# 降级类：回退 raw SQL 通道并打标（§2.4）
FALLBACK_CODES = frozenset({ErrorCode.E_UNSUPPORTED})


class QAError(Exception):
    """契约链路统一异常：错误码 / 消息 / 候选 / 提示 / 是否可重试。"""

    def __init__(
        self,
        code: ErrorCode | str,
        message: str,
        candidates: list[Any] | None = None,
        hint: str = "",
        retryable: bool | None = None,
    ) -> None:
        self.code = code if isinstance(code, ErrorCode) else ErrorCode(str(code))
        self.message = str(message or "")
        self.candidates = list(candidates or [])
        # 未显式指定时按错误码推导：可澄清类可重试，其余不可重试
        self.retryable = self.code in CLARIFIABLE_CODES if retryable is None else bool(retryable)
        self.hint = str(hint or "")
        # 门禁明细由 gates 在抛出前挂载（可选）
        self.gate_report: Any = None
        super().__init__(self.message)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code.value,
            "message": self.message,
            "candidates": self.candidates,
            "hint": self.hint,
            "retryable": self.retryable,
        }
