"""PostgreSQL ORM 会话（SQLAlchemy async engine + 短事务 session_scope）。

与 postgres_client.py 的分工：
  - postgres_client：asyncpg 裸 SQL 全局池（语义层 / 记忆域 / trace 等）；
  - 本模块：SQLAlchemy ORM 全局 engine，所有 ORM 业务域（agent-params、评测域等）共用；
  - 两者连同一个 PG 元数据库，池参数同源（.env 的 postgres_pool_min/max）；
  - 关闭时 system_app.stop() 分别调用 dispose_engine / shutdown_postgres_engine，各自幂等。

设计要点：
  1. engine 懒创建（启动阶段不建连），首次使用时在锁内双检，避免并发重复建池；
  2. 事务粒度 = 一次会话（短事务），正常退出提交、异常回滚后原样抛出。
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from db.postgres.dsn import build_dsn, to_async_dsn
from shared.config.config import get_settings

_engine: AsyncEngine | None = None
_factory: async_sessionmaker[AsyncSession] | None = None
# 建池与释放互斥：create_async_engine 为同步调用，锁内无 await 窗口，协程不会交错
_lock = asyncio.Lock()


def _async_dsn() -> str:
    """系统元数据库 ORM DSN，由 ORM 客户端自行构造。"""
    s = get_settings()
    dsn = build_dsn(s.postgres_host, s.postgres_port, s.postgres_user, s.postgres_password, s.postgres_db)
    return to_async_dsn(dsn)


async def get_engine() -> AsyncEngine:
    """进程级 ORM engine（懒创建，首次使用时真正建连）。"""
    global _engine, _factory
    engine = _engine
    if engine is not None:
        return engine
    async with _lock:
        if _engine is None:
            s = get_settings()
            pool_size = max(1, s.postgres_pool_min)
            _engine = create_async_engine(
                _async_dsn(),
                pool_size=pool_size,
                max_overflow=max(0, s.postgres_pool_max - pool_size),
                pool_pre_ping=True,
            )
            _factory = async_sessionmaker(_engine, expire_on_commit=False)
        return _engine


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    """事务会话：正常退出提交，异常回滚后抛出。

    用法：
        async with session_scope() as session:
            rows = (await session.execute(...)).scalars().all()
    """
    await get_engine()
    factory = _factory
    if factory is None:
        raise RuntimeError("ORM sessionmaker 未初始化")
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except BaseException:
            # 捕获 BaseException 才能覆盖 CancelledError（继承自 BaseException）：
            # 先回滚再原样抛出，避免取消时事务挂起占用连接
            with suppress(Exception):
                # 回滚自身失败不能覆盖原始异常
                await session.rollback()
            raise


async def get_db_session() -> AsyncIterator[AsyncSession]:
    """FastAPI 依赖：请求级会话，正常退出提交、异常回滚。

    由 session_scope 派生，供各业务 router 以 Depends(get_db_session) 注入；
    复用同一进程级 PG engine，不额外建池。
    """
    async with session_scope() as session:
        yield session


async def dispose_engine() -> None:
    """释放进程级 ORM engine 连接池（服务关闭时调用，幂等）。"""
    global _engine, _factory
    async with _lock:
        engine = _engine
        if engine is None:
            return
        await engine.dispose()
        _engine, _factory = None, None
