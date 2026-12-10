"""trace 管理端与 Prometheus 路由；业务逻辑均在 monitoring service。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from codegenx.ai_service.trace.monitoring import get_monitor_service
from codegenx.ai_service.trace.schema import (
    MonitorAllSessionQueryRequest,
    MonitorLlmDailyStats,
    MonitorPoolStatsVO,
    MonitorSessionListVO,
    MonitorSessionQueryRequest,
    MonitorSessionSummary,
    MonitorToolDailyStats,
    MonitorTurnSummary,
    TurnSpanTree,
)
from codegenx.gateway.middleware.auth import require_role
from codegenx.user_service.role.role_enum import UserRole
from shared.schema.common import BaseResponse, PageData
from shared.utils.result_utils import success

monitor_router = APIRouter(
    prefix="/stats/admin",
    tags=["monitor"],
    dependencies=[Depends(require_role(UserRole.ADMIN))],
)


@monitor_router.get("/monitor/pool", response_model=BaseResponse[MonitorPoolStatsVO])
async def internal_get_session_pool() -> BaseResponse[MonitorPoolStatsVO]:
    return success(await get_monitor_service().get_session_pool())


@monitor_router.get("/monitor/sessions/all", response_model=BaseResponse[MonitorSessionListVO])
async def internal_list_all_sessions(
    query: MonitorAllSessionQueryRequest = Depends(),
) -> BaseResponse[MonitorSessionListVO]:
    return success(await get_monitor_service().list_all_sessions(query))


@monitor_router.get("/monitor/sessions", response_model=BaseResponse[PageData[MonitorSessionSummary]])
async def internal_list_monitor_sessions(
    query: MonitorSessionQueryRequest = Depends(),
) -> BaseResponse[PageData[MonitorSessionSummary]]:
    return success(await get_monitor_service().list_sessions(query))


@monitor_router.get(
    "/monitor/sessions/{session_id}",
    response_model=BaseResponse[list[MonitorTurnSummary]],
)
async def internal_get_monitor_session_detail(session_id: str) -> BaseResponse[list[MonitorTurnSummary]]:
    return success(await get_monitor_service().get_session_detail(session_id))


@monitor_router.get(
    "/monitor/sessions/{session_id}/turns/{turn_id}/spans",
    response_model=BaseResponse[TurnSpanTree],
)
async def internal_get_monitor_turn_spans(session_id: str, turn_id: str) -> BaseResponse[TurnSpanTree]:
    return success(await get_monitor_service().get_turn_spans(session_id, turn_id))


@monitor_router.get("/monitor/tools/daily", response_model=BaseResponse[MonitorToolDailyStats])
async def internal_get_tool_daily_stats(
    days: int = Query(default=7, ge=1, le=30),
) -> BaseResponse[MonitorToolDailyStats]:
    return success(await get_monitor_service().get_tool_daily_stats(days))


@monitor_router.get("/monitor/llm/daily", response_model=BaseResponse[MonitorLlmDailyStats])
async def internal_get_llm_daily_stats(
    days: int = Query(default=7, ge=1, le=30),
) -> BaseResponse[MonitorLlmDailyStats]:
    return success(await get_monitor_service().get_llm_daily_stats(days))


metrics_router = APIRouter(tags=["metrics"])


@metrics_router.get("/metrics", response_class=PlainTextResponse)
async def get_metrics() -> PlainTextResponse:
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)
