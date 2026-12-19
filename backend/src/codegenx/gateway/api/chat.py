"""网关聊天路由 — SSE 流 + 限流 + userId 注入 + 项目成员校验 + 项目库解析。

进程内直调 ai_service 的流式处理器，不再经 HTTP 代理转发
（顺带修复了原代理指向不存在路径 /api/ai/codegen/stream 的问题）。

权限：gen/stop 均要求当前登录用户是 appId 项目的 owner/member/admin；
dbName 以 app 记录为准（后端覆盖前端传值，防伪造 dbName 查任意库）。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from codegenx.ai_service.agent_runtime.hitl import resolve_any
from codegenx.ai_service.api.router import generate_code_stream, stop_code_stream
from codegenx.ai_service.agent_runtime.ai_schema import AiServiceStopRequest, UserAIRequest
from codegenx.app_service import require_participant_by_id, resolve_allowed_schemas
from codegenx.gateway.middleware.auth import require_login
from codegenx.gateway.middleware.jwt_auth import JWTUser
from codegenx.gateway.services.rate_limit_service import RateLimitService
from db.postgres.dataset_catalog import PUBLIC_SCHEMAS
from db.postgres.orm_session import get_db_session
from db.redis.redis_client import get_redis_client
from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode
from shared.utils.result_utils import success

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("/gen/code")
async def chat_to_gen_code_post(
    payload: dict[str, Any],
    login_user: JWTUser = Depends(require_login),
    redis: Redis = Depends(get_redis_client),  # type: ignore[type-arg]
    db: AsyncSession = Depends(get_db_session),
):
    await RateLimitService(redis).check_user_rate_limit(login_user.user_id, "gen_code", 5)

    # ID 迁移后 appId 为 app_xxxx 字符串，直接透传（空值校验收口在 access 层）
    app_id = str(payload.get("appId") or "").strip()
    # 登录用户必须是项目 owner/member/admin
    app = await require_participant_by_id(db, app_id, login_user)

    if "userId" not in payload:
        payload["userId"] = str(login_user.user_id)

    # schemaName 后端以项目记录为准，覆盖前端传值（前端传值仅参考，防伪造查任意库）
    payload["schemaName"] = app.schema_name
    # 可用数据源白名单 = 项目授权 ∩ PUBLIC_SCHEMAS（admin 放行全部；agent 只聚焦 currentDb）
    scoped = await resolve_allowed_schemas(db, app_id, login_user, PUBLIC_SCHEMAS)
    payload["availableSchemas"] = scoped
    # 当前数据集必须落在项目授权白名单内，越界或非法值一律置空（由 agent 反问用户选择）
    if payload.get("currentDb") and payload["currentDb"] not in scoped:
        payload["currentDb"] = None

    request = UserAIRequest.model_validate(payload)
    # 显式传 login_user（内部直调时 Depends 默认值不会生效）+ db，
    # generate_code_stream 内部再按项目授权兜底裁剪，防绕过网关直调 ai 路由
    return await generate_code_stream(request, login_user=login_user, db=db)


@router.post("/ask")
async def chat_ask(
    payload: dict[str, Any],
    login_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
):
    """HITL 回传统一通道（审批/交互卡共用）：approve / reject / 点选 / 自由填写。

    - 审批回复：askId=挂起事件的 approval_id，value='approve'/'reject'，
      approve_with_edit 时带 editedArguments（改参后执行）；
    - 交互卡回复：askId=AskRequired 事件的 ask_id，value=点选项 value 或自由填写文本。
    resolve_any 跨闸门定位挂起项，由挂起侧校验器判定回传合法性（非法值 → 拒绝）。
    """
    app_id = str(payload.get("appId") or "").strip()
    await require_participant_by_id(db, app_id, login_user)

    ask_id = str(payload.get("askId") or "").strip()
    if not ask_id:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "askId 不能为空")
    value = str(payload.get("value") or "").strip()
    if not value:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "value 不能为空")
    edited = payload.get("editedArguments")
    resolved = resolve_any(
        ask_id,
        value=value,
        reason=str(payload.get("reason") or ""),
        edited_arguments=edited if isinstance(edited, dict) and edited else None,
    )
    if not resolved:
        # 已超时 / 已被处理 / id 不存在 / 非法选项：前端提示刷新即可
        raise BusinessException(ErrorCode.NOT_FOUND_ERROR, "交互项不存在或已处理")
    return success({"askId": ask_id, "value": value})


@router.post("/stop")
async def chat_to_gen_code_stop(
    payload: dict[str, Any],
    login_user: JWTUser = Depends(require_login),
    db: AsyncSession = Depends(get_db_session),
):
    # ID 迁移后 appId 为 app_xxxx 字符串，直接透传（空值校验收口在 access 层）
    app_id = str(payload.get("appId") or "").strip()
    await require_participant_by_id(db, app_id, login_user)

    if "userId" not in payload:
        payload["userId"] = str(login_user.user_id)

    request = AiServiceStopRequest.model_validate(payload)
    # 显式传 login_user，内部直调时 Depends 默认值不会生效
    return await stop_code_stream(request, login_user=login_user)
