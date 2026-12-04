"""服务间内部凭证校验：X-Internal-Token 静态 token（区别于用户 JWT 登录）。

用于内部专用端点（如评测重放 /ai/internal/chat/gen）：调用方是本服务自己的
评测模块，无用户态；凭配置的共享 token 鉴权，token 未配置则端点整体禁用。
"""

from fastapi import Request

from codegenx.ai_service.utils.config import config
from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode


async def require_internal_token(request: Request) -> None:
    """校验内部凭证：未配置 token = 禁用所有内部端点；不匹配 = 403。"""
    expected = getattr(config.eval_config, "internal_token", "")
    if not expected:
        # 未配置即禁用：防止误把内部端点暴露成无鉴权后门
        raise BusinessException(ErrorCode.FORBIDDEN_ERROR, "内部接口未启用（未配置 internalToken）")
    provided = request.headers.get("X-Internal-Token", "")
    if provided != expected:
        raise BusinessException(ErrorCode.FORBIDDEN_ERROR, "内部接口凭证无效")
