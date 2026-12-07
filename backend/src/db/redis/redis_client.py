"""Redis client singleton."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from urllib.parse import quote_plus

import redis.asyncio as redis

from shared.config.config import get_settings

settings = get_settings()
_auth = f":{quote_plus(settings.redis_password)}@" if settings.redis_password else ""
_dsn = f"redis://{_auth}{settings.redis_host}:{settings.redis_port}/{settings.redis_db}"
redis_client = redis.from_url(_dsn, decode_responses=True)


# 同MySQL的，也是fastapi的依赖注入函数，认证时会用到
async def get_redis_client() -> AsyncGenerator[redis.Redis, None]:
    yield redis_client
