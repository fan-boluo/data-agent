"""权限解析 fail-closed 异常（语义层自有错误类型）。

行权限 required 策略解析不到可用范围时抛出。语义层不得依赖指标查询域的
QAError/ErrorCode（否则形成 semantic ↔ metric_query 循环依赖）；需要契约错误协议
的调用方（契约编译 / 执行复核）在本域边界把它翻译成 E_PERMISSION_DENIED。
"""

from __future__ import annotations

from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode


class PermissionScopeDeniedError(BusinessException):
    """行权限 fail-closed：required 策略无可用范围，绝不能退化成"不限制"。"""

    def __init__(self, message: str, hint: str = "") -> None:
        super().__init__(ErrorCode.FORBIDDEN_ERROR, message)
        self.hint = str(hint or "")
