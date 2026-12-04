from __future__ import annotations

from typing import NoReturn

from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode, ErrorCodeBase


class ThrowUtils:
    @staticmethod
    def throw(
        error: ErrorCodeBase | BusinessException | int = ErrorCode.SYSTEM_ERROR,
        message: str | None = None,
    ) -> NoReturn:
        """直接抛出业务异常。

        用于 `if x is None:` 这类判空分支：throw_if 不是条件收敛点，
        无法让类型检查器收窄类型，直接抛 NoReturn 才能。
        """
        if isinstance(error, BusinessException):
            raise error
        raise BusinessException(error, message)

    @staticmethod
    def throw_if(
        condition: bool,
        error: ErrorCodeBase | BusinessException | int = ErrorCode.SYSTEM_ERROR,
        message: str | None = None,
    ) -> None:
        if not condition:
            return
        ThrowUtils.throw(error, message)
