"""问数路由层（docs/问数设计.md §3.1，B8 v2）：三路由 + RouteDecision 消费通道。"""

from codegenx.ai_service.qa.router import (
    CONSTRAINT_INTENT_ONLY,
    CONSTRAINT_NO_DATA_TOOLS,
    CONSTRAINT_NO_RAW_SQL,
    ROUTE_AGENT_MAP,
    ROUTE_AUTO,
    ROUTE_CHAT,
    ROUTE_METRIC,
    ROUTE_PLAN,
    RouteDecision,
    route_request,
)

__all__ = [
    "CONSTRAINT_INTENT_ONLY",
    "CONSTRAINT_NO_DATA_TOOLS",
    "CONSTRAINT_NO_RAW_SQL",
    "ROUTE_AGENT_MAP",
    "ROUTE_AUTO",
    "ROUTE_CHAT",
    "ROUTE_METRIC",
    "ROUTE_PLAN",
    "RouteDecision",
    "route_request",
]
