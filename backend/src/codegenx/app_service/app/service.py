"""app 子模块 service：项目 CRUD 用例 + 事务边界 + 业务校验。

只产出 VO / 标量 / 内部结果；数据访问下沉到 app.repository，
数据集授权交给 dataset.service，项目 schema 交给 db_manager。
"""

from __future__ import annotations

from contextlib import suppress
from math import ceil

from sqlalchemy.ext.asyncio import AsyncSession

from codegenx.app_service import access
from codegenx.app_service.app import repository as app_repo
from codegenx.app_service.app.request import (
    AppAddRequest,
    AppAdminUpdateRequest,
    AppQueryRequest,
    AppUpdateRequest,
)
from codegenx.app_service.app.vo import AppVO
from codegenx.app_service.dataset.service import (
    dataset_vos,
    dataset_vos_by_app_ids,
    insert_default_datasets,
    invalidate_dataset_cache,
)
from codegenx.app_service.db_manager import create_project_database
from codegenx.gateway.middleware.jwt_auth import JWTUser
from codegenx.resource_service.grant import service as grant_service
from db.postgres.tables.platform import App, AppDataset
from shared.constants import get_code_dir
from shared.exceptions.error_code import ErrorCode
from shared.exceptions.throw_utils import ThrowUtils
from shared.schema.common import PageData


async def get_existing_app(db: AsyncSession, app_id: str) -> App:
    """取项目记录，不存在抛 NOT_FOUND_ERROR（跨域/跨子包复用的取数入口）。"""
    ThrowUtils.throw_if(not app_id, ErrorCode.PARAMS_ERROR, "应用 ID 错误")
    app = await app_repo.get_by_id(db, app_id)
    ThrowUtils.throw_if(app is None, ErrorCode.NOT_FOUND_ERROR, "应用不存在")
    return app  # type: ignore[return-value]


class AppService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create_app(
        self, app_add_request: AppAddRequest, login_user: JWTUser, trace_id: str | None = None
    ) -> str:
        app_name = app_add_request.app_name.strip()
        ThrowUtils.throw_if(not app_name, ErrorCode.PARAMS_ERROR, "项目名称不能为空")
        ThrowUtils.throw_if(len(app_name) > 20, ErrorCode.PARAMS_ERROR, "项目名称不能超过20字")
        db_name = app_add_request.db_name.strip() if app_add_request.db_name else None
        from shared import log

        log.info(
            "app-service create app start traceId={} userId={} appName={} dbName={}",
            trace_id,
            login_user.user_id,
            app_name,
            db_name,
        )
        app_id = await app_repo.generate_unique_id(self.db)
        app = app_repo.add(self.db, app_id, login_user.user_id, app_name, db_name)
        # 只 flush 取 id，不提前提交：后续任一步失败都能整体回滚 app 记录
        await self.db.flush()

        try:
            # 业务库授权：与 app 同一事务写入。未指定则按 PUBLIC_DATASETS 全量（存量行为）
            insert_default_datasets(
                self.db, str(app.id), app_add_request.datasets, str(login_user.user_id)
            )

            # 能力授权初始化（PG 独立事务，失败时按 appId 补偿清理）
            await grant_service.init_app_grants(str(app.id))

            # 项目 schema：CREATE SCHEMA IF NOT EXISTS，幂等
            if db_name:
                await create_project_database(db_name)
                log.info(
                    "app-service create app schema created traceId={} appId={} dbName={}",
                    trace_id,
                    app.id,
                    db_name,
                )

            # 每个用户的项目目录相互隔离：.data/{userId}/{appId}/code
            code_dir = get_code_dir(login_user.user_id, app.id)
            code_dir.mkdir(parents=True, exist_ok=True)

            await self.db.commit()
        except Exception:
            await self.db.rollback()
            # 跨库无法同事务：PG 侧已提交的授权按 appId 补偿删除
            with suppress(Exception):
                await grant_service.remove_app_grants(str(app.id))
            raise

        log.info(
            "app-service create app completed traceId={} userId={} appId={} codeDir={}",
            trace_id,
            login_user.user_id,
            app.id,
            code_dir,
        )
        return app.id

    async def delete_app(self, app_id: str, login_user: JWTUser) -> bool:
        app = await get_existing_app(self.db, app_id)
        await access.require_manager(self.db, app, login_user)
        await self._delete_app_by_id(app_id)
        return True

    async def delete_app_by_admin(self, app_id: str, login_user: JWTUser) -> bool:
        self._require_admin(login_user)
        await self._delete_app_by_id(app_id)
        return True

    async def _delete_app_by_id(self, app_id: str) -> None:
        """删除项目：物理删 app 与授权记录；成员记录逻辑删除。"""
        from sqlalchemy import delete

        await get_existing_app(self.db, app_id)
        await app_repo.hard_delete(self.db, app_id)
        await self.db.execute(delete(AppDataset).where(AppDataset.app_id == app_id))
        await app_repo.soft_delete_members(self.db, app_id)
        await self.db.commit()
        invalidate_dataset_cache(app_id)

    async def get_app_vo_by_id(self, app_id: str, login_user: JWTUser) -> AppVO:
        app = await self._get_viewable_app(app_id, login_user)
        owner_names = await app_repo.owner_names(self.db, {app.owner})
        vo = self._to_app_vo(app, owner_names.get(app.owner))
        vo.datasets = await dataset_vos(self.db, app_id)
        return vo

    async def update_app(self, request: AppUpdateRequest, login_user: JWTUser) -> bool:
        from sqlalchemy import delete

        app = await get_existing_app(self.db, request.id)
        await access.require_manager(self.db, app, login_user)
        if request.app_name is not None:
            app.app_name = request.app_name
        if request.datasets is not None:
            await self.db.execute(delete(AppDataset).where(AppDataset.app_id == request.id))
            insert_default_datasets(self.db, request.id, request.datasets, str(login_user.user_id))
            invalidate_dataset_cache(request.id)
        await self.db.commit()
        return True

    async def admin_update_app(self, request: AppAdminUpdateRequest, login_user: JWTUser) -> bool:
        from sqlalchemy import delete

        self._require_admin(login_user)
        app = await get_existing_app(self.db, request.id)
        if request.app_name is not None:
            app.app_name = request.app_name
        if request.datasets is not None:
            await self.db.execute(delete(AppDataset).where(AppDataset.app_id == request.id))
            insert_default_datasets(self.db, request.id, request.datasets, str(login_user.user_id))
            invalidate_dataset_cache(request.id)
        await self.db.commit()
        return True

    async def list_my_app_vo_by_page(
        self, query_request: AppQueryRequest, login_user: JWTUser
    ) -> PageData[AppVO]:
        # 我参与的项目：属主或成员
        return await self._list_app_vo_by_page(query_request, login_user=login_user)

    async def list_all_app_vo_by_page(
        self, query_request: AppQueryRequest, login_user: JWTUser
    ) -> PageData[AppVO]:
        self._require_admin(login_user)
        return await self._list_app_vo_by_page(query_request)

    async def _list_app_vo_by_page(
        self, query_request: AppQueryRequest, login_user: JWTUser | None = None
    ) -> PageData[AppVO]:
        page_num = query_request.page_num if query_request.page_num > 0 else 1
        page_size = query_request.page_size if 0 < query_request.page_size <= 20 else 10
        order_field = self._order_field(query_request)
        stmt = await app_repo.build_query(
            self.db,
            query_request.id,
            query_request.app_name,
            login_user.user_id if login_user is not None else None,
            order_field,
            query_request.sort_order == "ascend",
        )
        total_row = await app_repo.count(self.db, stmt)
        rows = await app_repo.page(self.db, stmt, (page_num - 1) * page_size, page_size)
        # 批量查属主用户名与业务库授权，避免逐条 N+1
        owner_names = await app_repo.owner_names(self.db, {row.owner for row in rows})
        datasets_by_app = await dataset_vos_by_app_ids(self.db, {str(row.id) for row in rows})
        records = []
        for item in rows:
            vo = self._to_app_vo(item, owner_names.get(item.owner))
            vo.datasets = datasets_by_app.get(str(item.id), [])
            records.append(vo)
        return PageData[AppVO](
            records=records,
            page_number=page_num,
            page_size=page_size,
            total_page=ceil(total_row / page_size) if total_row else 0,
            total_row=total_row,
            optimizeCountQuery=True,
        )

    @staticmethod
    def _order_field(query_request: AppQueryRequest):
        field = getattr(App, query_request.sort_field, None) if query_request.sort_field else None
        return field if field is not None else App.create_time

    async def _get_viewable_app(self, app_id: str, login_user: JWTUser) -> App:
        """查看详情：成员即可（admin 天然放行）。"""
        app = await get_existing_app(self.db, app_id)
        await access.require_participant(self.db, app, login_user)
        return app

    def _to_app_vo(self, app: App, owner_name: str | None = None) -> AppVO:
        return AppVO.model_validate(
            {
                "id": app.id,
                "appName": app.app_name,
                "owner": app.owner,
                "ownerName": owner_name,
                "dbName": app.db_name,
                "createTime": app.create_time,
                "updateTime": app.update_time,
            }
        )

    @staticmethod
    def _require_admin(login_user: JWTUser) -> None:
        ThrowUtils.throw_if(login_user.user_role != "admin", ErrorCode.NO_AUTH_ERROR, "仅管理员可执行该操作")
