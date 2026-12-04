"""内部专用端点（/api/ai/internal/*，服务间凭证，非用户 JWT）。

目前仅评测重放在用：runner / eval CLI 通过 X-Internal-Token 直连本端点，
替代原先"以管理员账号登录取 JWT 再打公开 /chat/gen"的方式 —— 不依赖
user 服务在线与明文账号配置，评测会话落在独立租户（userId=0）不污染真实用户。
公开端点的 user 注入 / schema 白名单 / hook 语义在此保持一致。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from codegenx.ai_service.api.router import _validate_call_context, get_app
from codegenx.ai_service.eval.run.runner import prepare_eval_request
from codegenx.ai_service.hook import HookAction, HookContext, HookEvent, hook_manager
from codegenx.ai_service.schema.ai_schema import UserAIRequest
from codegenx.gateway.middleware.internal_token import require_internal_token
from shared import log
from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode

internal_router = APIRouter(
    prefix="/ai/internal",
    tags=["ai-internal"],
    dependencies=[Depends(require_internal_token)],
)


@internal_router.post("/chat/gen")
async def internal_chat_stream(request: UserAIRequest):
    """评测重放流式对话：与公开 /chat/gen 同一执行链路，仅鉴权方式不同。"""
    prepare_eval_request(request)  # 三件事兜底：userId=0 / schema 白名单 / submit_answer 指令
    _validate_call_context(request)
    ctx = HookContext(event=HookEvent.ON_USER_INPUT, data={"user_input": request.message})
    res = await hook_manager.emit(HookEvent.ON_USER_INPUT, ctx)
    if res.action == HookAction.BLOCKED:
        raise BusinessException(ErrorCode.FORBIDDEN_ERROR, str(res.message))
    log.info(
        "ai-service internal stream traceId={} requestId={} appId={} messageLen={}",
        request.trace_id,
        request.request_id,
        request.app_id,
        len(request.message),
    )
    stream = get_app().chat_service.stream_message(request)

    async def event_stream():
        async for chunk in stream:
            yield chunk

    return StreamingResponse(event_stream(), media_type="text/plain")
