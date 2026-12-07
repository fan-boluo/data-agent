"""业务库数据集用例：项目授权管理 + 数据集目录 + 问答白名单选择。

数据集选择权限（白名单 = 项目授权 ∩ PUBLIC_SCHEMAS）原先散落在 access 与
AppService 中，现统一收口到本模块，业务库目录与连接配置在 db.postgres.business_client。

权限敏感，默认直读库不缓存；单实例高频读可按需开启 TTL 缓存（见 _DATASET_CACHE_TTL）。
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterable

from sqlalchemy.ext.asyncio import AsyncSession

from codegenx.app_service import access
from codegenx.app_service.dataset import repository as dataset_repo
from codegenx.app_service.dataset.request import DatasetRef
from codegenx.app_service.dataset.vo import AppDatasetVO
from codegenx.gateway.middleware.jwt_auth import JWTUser
from db.postgres.business_client import PUBLIC_DATASETS
from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode
from shared.exceptions.throw_utils import ThrowUtils

# 数据集授权缓存：默认 TTL=0（关闭，直读库）。权限敏感场景开启会有最长 TTL 的回收延迟，
# 且多实例部署 TTL 内短暂不一致；如需开启改为正整数并配合 invalidate_dataset_cache。
_DATASET_CACHE_TTL = 0.0
_dataset_cache: dict[str, tuple[float, tuple[str, ...]]] = {}
_dataset_cache_lock = asyncio.Lock()


def invalidate_dataset_cache(app_id: str | None = None) -> None:
    """授权变更后按 appId 失效；app_id=None 清空全部（进程内）。"""
    if app_id is None:
        _dataset_cache.clear()
    else:
        _dataset_cache.pop(app_id, None)


# ------------------------------------------------------------ 数据集目录


def dataset_labels() -> dict[tuple[str, str], str | None]:
    """(db, schema) → label 映射，供授权 VO 反查展示名。"""
    return {(d["db"], d["schema"]): d.get("label") for d in PUBLIC_DATASETS}


def dataset_candidates() -> list[dict[str, str]]:
    """全部可授权数据集候选项（仅 value/label，不含连接信息）。"""
    return [{"value": f"{d['db']}.{d['schema']}", "label": d["label"]} for d in PUBLIC_DATASETS]


def dataset_label_map() -> dict[str, str]:
    """'db.schema' → label 映射。"""
    return {f"{d['db']}.{d['schema']}": d["label"] for d in PUBLIC_DATASETS}


# ------------------------------------------------------------ 项目授权管理


def _pairs_from_refs(refs: list[DatasetRef] | None) -> set[tuple[str, str]]:
    """授权引用 → (db, schema) 集合；None 表示按 PUBLIC_DATASETS 全量授权（存量行为）。

    显式传入但字段缺失的引用直接报错，不静默丢弃——避免实际授权与用户意图不一致。
    """
    if refs is None:
        return {(d["db"], d["schema"]) for d in PUBLIC_DATASETS}
    pairs: set[tuple[str, str]] = set()
    for ref in refs:
        db_name = str(ref.db_name or "").strip()
        schema_name = str(ref.schema_name or "").strip()
        ThrowUtils.throw_if(
            not db_name or not schema_name,
            ErrorCode.PARAMS_ERROR,
            f"数据集引用不完整: {ref.db_name}.{ref.schema_name}",
        )
        pairs.add((db_name, schema_name))
    return pairs


def insert_default_datasets(
    db: AsyncSession, app_id: str, refs: list[DatasetRef] | None, granted_by: str
) -> None:
    """把授权引用写入 app_dataset（调用方负责 flush/commit）。

    未指定时按 PUBLIC_DATASETS 全量；显式传入时校验必须在登记目录内，
    未登记数据集拒绝写入（运行期 business_client 还会显式报错兜底）。
    """
    known = dataset_labels()
    for db_name, schema_name in _pairs_from_refs(refs):
        ThrowUtils.throw_if(
            (db_name, schema_name) not in known,
            ErrorCode.PARAMS_ERROR,
            f"未登记的数据集: {db_name}.{schema_name}",
        )
        dataset_repo.add(db, app_id, db_name, schema_name, granted_by)


async def dataset_vos(db: AsyncSession, app_id: str) -> list[AppDatasetVO]:
    """项目详情：按 app_dataset 组装 VO，label 从 PUBLIC_DATASETS 反查（未登记则无 label）。"""
    labels = dataset_labels()
    rows = await dataset_repo.list_rows(db, app_id)
    return [
        AppDatasetVO(
            db_name=row.db_name,
            schema_name=row.schema_name,
            label=labels.get((row.db_name, row.schema_name)),
        )
        for row in rows
    ]


async def dataset_vos_by_app_ids(db: AsyncSession, app_ids: set[str]) -> dict[str, list[AppDatasetVO]]:
    """批量查多个项目的授权，返回 {appId: [VO...]}，空集合直接返回空 dict。"""
    if not app_ids:
        return {}
    labels = dataset_labels()
    rows = await dataset_repo.list_rows_by_app_ids(db, app_ids)
    out: dict[str, list[AppDatasetVO]] = {app_id: [] for app_id in app_ids}
    for row in rows:
        out.setdefault(row.app_id, []).append(
            AppDatasetVO(
                db_name=row.db_name,
                schema_name=row.schema_name,
                label=labels.get((row.db_name, row.schema_name)),
            )
        )
    return out


async def list_datasets(db: AsyncSession, app_id: str, login_user: JWTUser) -> list[AppDatasetVO]:
    """项目详情：返回可访问业务库授权列表（参与成员可见）。"""
    app = await access.require_participant_by_id(db, app_id, login_user)
    return await dataset_vos(db, str(app.id))


async def update_datasets(
    db: AsyncSession, app_id: str, refs: list[DatasetRef], login_user: JWTUser
) -> list[AppDatasetVO]:
    """管理类操作：覆盖式更新项目业务库授权（owner/admin）。"""
    from codegenx.app_service.app.service import get_existing_app

    app = await get_existing_app(db, app_id)
    await access.require_manager(db, app, login_user)
    # 先删后插（同事务），保证集合语义
    await dataset_repo.delete_by_app(db, app_id)
    insert_default_datasets(db, app_id, refs, str(login_user.user_id))
    await db.commit()
    invalidate_dataset_cache(app_id)
    return await dataset_vos(db, app_id)


# ------------------------------------------------------------ 数据集选择权限（问答白名单）


def _dataset_key(db_name: str, schema_name: str) -> str:
    """app_dataset 的 db+schema → 对外 "db.schema" 形态。"""
    return f"{db_name}.{schema_name}"


async def _query_allowed_datasets(db: AsyncSession, app_id: str) -> tuple[str, ...]:
    """直读 app_dataset，返回去重后的 'db.schema' 元组。"""
    pairs = await dataset_repo.query_allowed_pairs(db, app_id)
    return tuple({_dataset_key(db_name, schema_name) for db_name, schema_name in pairs})


async def list_allowed_datasets(db: AsyncSession, app_id: str) -> list[str]:
    """项目可访问的业务数据集，返回 'db.schema' 形态。

    默认直读库（权限敏感，避免 TTL 内授权回收延迟）。需要高频读时把
    _DATASET_CACHE_TTL 设为正整数，并在授权变更后调用 invalidate_dataset_cache(app_id)。
    """
    if not app_id:
        return []
    if _DATASET_CACHE_TTL <= 0:
        return list(await _query_allowed_datasets(db, app_id))

    now = time.monotonic()
    cached = _dataset_cache.get(app_id)
    if cached is not None and cached[0] > now:
        return list(cached[1])
    async with _dataset_cache_lock:
        now = time.monotonic()
        cached = _dataset_cache.get(app_id)
        if cached is not None and cached[0] > now:
            return list(cached[1])
        datasets = await _query_allowed_datasets(db, app_id)
        _dataset_cache[app_id] = (now + _DATASET_CACHE_TTL, datasets)
        return list(datasets)


def allowed_schemas(allowed: Iterable[str], public_schemas: Iterable[str]) -> list[str]:
    """问答白名单 = 项目授权 ∩ PUBLIC_SCHEMAS，保持 PUBLIC_SCHEMAS 顺序。"""
    allowed_set = set(allowed)
    return [s for s in public_schemas if s in allowed_set]


async def resolve_allowed_schemas(
    db: AsyncSession, app_id: str, login_user: JWTUser, public_schemas: Iterable[str]
) -> list[str]:
    """问答白名单统一入口：admin 放行全部公共数据集，其余按项目授权 ∩ PUBLIC_SCHEMAS。"""
    if login_user.user_role == "admin":
        return list(public_schemas)
    allowed = await list_allowed_datasets(db, app_id)
    return allowed_schemas(allowed, public_schemas)


async def require_dataset(db: AsyncSession, app_id: str, dataset: str) -> None:
    """校验数据集在项目授权内，否则抛 NO_AUTH_ERROR。

    dataset 为 'db.schema' 形态；admin 由调用方（require_* 返回 role）决定是否放行，
    本函数只做授权集合判定。
    """
    raw = str(dataset or "").strip()
    if not raw:
        return  # 空值表示未选择数据集，由上层决定反问用户
    if raw not in (await list_allowed_datasets(db, app_id)):
        raise BusinessException(ErrorCode.NO_AUTH_ERROR, f"数据集 {raw} 未授权给该项目")
