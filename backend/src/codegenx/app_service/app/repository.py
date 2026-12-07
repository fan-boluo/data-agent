"""platform.app 数据访问：只做查询/写入，不判断业务规则、不 commit。"""

from __future__ import annotations

from sqlalchemy import Select, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from db.postgres.tables.platform import App, AppMember, User
from shared.utils.id_utils import generate_app_id


async def get_by_id(db: AsyncSession, app_id: str) -> App | None:
    return await db.get(App, app_id)


async def exists_id(db: AsyncSession, app_id: str) -> bool:
    return bool(await db.scalar(select(App.id).where(App.id == app_id)))


async def exists_schema_name(db: AsyncSession, schema_name: str) -> bool:
    """检查项目 schema 名是否已被其他项目占用（项目自建 schema 全局唯一）。"""
    return bool(await db.scalar(select(App.id).where(App.schema_name == schema_name).limit(1)))


async def generate_unique_id(db: AsyncSession) -> str:
    """生成 app_xxxx 前缀 ID，撞主键时重试（最多 5 次）。"""
    for _ in range(5):
        new_id = generate_app_id()
        if not await exists_id(db, new_id):
            return new_id
    raise RuntimeError("应用ID生成失败，请重试")


def add(db: AsyncSession, app_id: str, owner: str, app_name: str, schema_name: str | None) -> App:
    app = App(id=app_id, owner=owner, app_name=app_name, schema_name=schema_name)
    db.add(app)
    return app


async def build_query(
    db: AsyncSession,
    id: str | None,
    app_name: str | None,
    login_user_id: str | None,
    order_field,
    ascending: bool,
) -> Select:
    """构造分页查询（属主或成员可见；admin 传 login_user_id=None 查全量）。"""
    stmt = select(App)
    if id is not None:
        stmt = stmt.where(App.id == id)
    if app_name:
        stmt = stmt.where(App.app_name.like(f"%{app_name}%"))
    if login_user_id is not None:
        member_app_ids = select(AppMember.app_id).where(
            AppMember.user_id == login_user_id,
            AppMember.is_delete == 0,
        )
        stmt = stmt.where(or_(App.owner == login_user_id, App.id.in_(member_app_ids)))
    return stmt.order_by(order_field if ascending else order_field.desc())


async def count(db: AsyncSession, stmt: Select) -> int:
    total = await db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    return int(total or 0)


async def page(db: AsyncSession, stmt: Select, offset: int, limit: int) -> list[App]:
    result = await db.execute(stmt.offset(offset).limit(limit))
    return list(result.scalars().all())


async def owner_names(db: AsyncSession, owner_ids: set[str]) -> dict[str, str | None]:
    """按属主 ID 批量查用户名，返回 {userId: userName}。"""
    ids = [i for i in owner_ids if i is not None]
    if not ids:
        return {}
    rows = await db.execute(select(User.id, User.user_name).where(User.id.in_(ids)))
    return {uid: name for uid, name in rows.all()}


async def soft_delete_members(db: AsyncSession, app_id: str) -> None:
    await db.execute(update(AppMember).where(AppMember.app_id == app_id).values(is_delete=1))


async def hard_delete(db: AsyncSession, app_id: str) -> None:
    await db.execute(delete(App).where(App.id == app_id))
