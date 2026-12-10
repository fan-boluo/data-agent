"""app 子模块 service：项目 CRUD 用例 + 事务边界 + 业务校验。

只产出 VO / 标量 / 内部结果；数据访问下沉到 app.repository，
数据集授权交给 dataset.service，项目库账号与 schema 交给 project_db.service。
"""

from __future__ import annotations

import shutil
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
from codegenx.app_service.project_db import service as project_db_service
from codegenx.gateway.middleware.jwt_auth import JWTUser
from codegenx.resource_service.grant import service as grant_service
from codegenx.user_service.role import grant_project_admin
from db.postgres.tables.platform import App, AppDataset
from shared import log
from shared.constants import get_code_dir
from shared.exceptions.business_exception import BusinessException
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

    async def create_app(self, app_add_request: AppAddRequest, login_user: JWTUser, trace_id: str | None = None) -> str:
        app_name = app_add_request.app_name.strip()
        ThrowUtils.throw_if(not app_name, ErrorCode.PARAMS_ERROR, "项目名称不能为空")
        ThrowUtils.throw_if(len(app_name) > 20, ErrorCode.PARAMS_ERROR, "项目名称不能超过20字")
        schema_name = app_add_request.schema_name.strip() if app_add_request.schema_name else None
        log.info(
            "app-service create app start traceId={} userId={} appName={} schemaName={}",
            trace_id,
            login_user.user_id,
            app_name,
            schema_name,
        )
        app_id = await app_repo.generate_unique_id(self.db)
        app = app_repo.add(self.db, app_id, login_user.user_id, app_name, schema_name)
        # 只 flush 取 id，不提前提交：后续任一步失败都能整体回滚 app 记录
        await self.db.flush()

        created_schema = False
        try:
            # 项目创建人自动获得全局「项目管理员」角色，同事务写入（无独立 commit）
            await grant_project_admin(self.db, login_user.user_id)

            # 业务库授权：与 app 同一事务写入。未指定则按 PUBLIC_DATASETS 全量（存量行为）
            insert_default_datasets(self.db, str(app.id), app_add_request.datasets, str(login_user.user_id))

            # 能力授权初始化（PG 独立事务，失败时按 appId 补偿清理）
            await grant_service.init_app_grants(str(app.id))

            # 项目 schema 与账号登记：DDL 幂等，账号实体由运维按登记信息创建
            if schema_name:
                # schema 名先做格式校验（非法名以 PARAMS_ERROR 而非系统错误暴露）
                try:
                    project_db_service.validate_schema_name(schema_name)
                except ValueError as exc:
                    raise BusinessException(ErrorCode.PARAMS_ERROR, str(exc)) from exc
                # schema 全局唯一：禁止多项目映射同一 schema，避免跨项目数据可见
                ThrowUtils.throw_if(
                    await app_repo.exists_schema_name(self.db, schema_name)
                    or await project_db_service.schema_taken(self.db, schema_name),
                    ErrorCode.PARAMS_ERROR,
                    f"项目 schema 名 {schema_name} 已被其他项目使用",
                )
                credentials = project_db_service.build_credentials(str(app.id), schema_name)
                # 记录是否本次新建：补偿时只回退自己创建的 schema，不动存量 schema
                created_schema = not await project_db_service.schema_exists(schema_name)
                await project_db_service.create_schema(schema_name)
                project_db_service.register(self.db, str(app.id), credentials)
                log.info(
                    "app-service create app schema created traceId={} appId={} schemaName={} account={}",
                    trace_id,
                    app.id,
                    schema_name,
                    credentials.account,
                )

            # 每个用户的项目目录相互隔离：.data/{userId}/{appId}/code
            code_dir = get_code_dir(login_user.user_id, app.id)
            code_dir.mkdir(parents=True, exist_ok=True)

            await self.db.commit()
        except Exception:
            await self.db.rollback()
            # 跨库无法同事务：补偿本次调用已提交的外部写入（幂等，失败记录日志不吞掉）
            if created_schema and schema_name:
                try:
                    await project_db_service.drop_schema(schema_name)
                except Exception:
                    log.error(
                        "app-service create app 补偿失败：drop schema traceId={} appId={} schemaName={}",
                        trace_id,
                        app.id,
                        schema_name,
                    )
            try:
                await grant_service.remove_app_grants(str(app.id))
            except Exception:
                log.error(
                    "app-service create app 补偿失败：remove grants traceId={} appId={}",
                    trace_id,
                    app.id,
                )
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
        """删除项目：物理删 app 与授权记录；成员记录逻辑删除。

        项目库 schema 及其中数据有意保留（历史数据不随项目删除消失，仅移除
        账号登记）；tool/skill 授权与项目代码目录在 DB 提交后跨库/磁盘清理，
        失败记录日志不回滚删除（孤儿残留可按日志人工补偿）。
        """
        from sqlalchemy import delete

        app = await get_existing_app(self.db, app_id)
        await app_repo.hard_delete(self.db, app_id)
        await self.db.execute(delete(AppDataset).where(AppDataset.app_id == app_id))
        await project_db_service.remove_registration(self.db, app_id)
        await app_repo.soft_delete_members(self.db, app_id)
        await self.db.commit()
        invalidate_dataset_cache(app_id)

        # 跨库清理：tool/skill 授权（remove_app_grants 幂等）
        try:
            await grant_service.remove_app_grants(app_id)
        except Exception:
            log.error("app-service delete app 清理授权失败 appId={}", app_id)

        # 磁盘清理：项目代码目录 .data/{owner}/{appId}/code
        code_dir = get_code_dir(app.owner, app_id)
        if code_dir.exists():
            try:
                shutil.rmtree(code_dir)
            except Exception:
                log.error("app-service delete app 清理代码目录失败 appId={} codeDir={}", app_id, code_dir)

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
            app.app_name = self._validate_app_name(request.app_name)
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
            app.app_name = self._validate_app_name(request.app_name)
        if request.datasets is not None:
            await self.db.execute(delete(AppDataset).where(AppDataset.app_id == request.id))
            insert_default_datasets(self.db, request.id, request.datasets, str(login_user.user_id))
            invalidate_dataset_cache(request.id)
        await self.db.commit()
        return True

    async def list_my_app_vo_by_page(self, query_request: AppQueryRequest, login_user: JWTUser) -> PageData[AppVO]:
        # 我参与的项目：属主或成员
        return await self._list_app_vo_by_page(query_request, login_user=login_user)

    async def list_all_app_vo_by_page(self, query_request: AppQueryRequest, login_user: JWTUser) -> PageData[AppVO]:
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

    # 排序字段白名单（含前端 camelCase 形态）：防止任意 getattr 撞上模型非列属性
    _ORDERABLE_FIELDS: dict[str, object] = {
        "id": App.id,
        "appName": App.app_name,
        "app_name": App.app_name,
        "schemaName": App.schema_name,
        "schema_name": App.schema_name,
        "createTime": App.create_time,
        "create_time": App.create_time,
        "updateTime": App.update_time,
        "update_time": App.update_time,
    }

    @staticmethod
    def _validate_app_name(raw: str) -> str:
        """项目名统一校验：创建与更新共用同一规则（非空、≤20 字）。"""
        name = str(raw or "").strip()
        ThrowUtils.throw_if(not name, ErrorCode.PARAMS_ERROR, "项目名称不能为空")
        ThrowUtils.throw_if(len(name) > 20, ErrorCode.PARAMS_ERROR, "项目名称不能超过20字")
        return name

    @classmethod
    def _order_field(cls, query_request: AppQueryRequest):
        field = cls._ORDERABLE_FIELDS.get(query_request.sort_field or "")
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
                "schemaName": app.schema_name,
                "createTime": app.create_time,
                "updateTime": app.update_time,
            }
        )

    @staticmethod
    def _require_admin(login_user: JWTUser) -> None:
        ThrowUtils.throw_if(login_user.user_role != "admin", ErrorCode.NO_AUTH_ERROR, "仅管理员可执行该操作")
