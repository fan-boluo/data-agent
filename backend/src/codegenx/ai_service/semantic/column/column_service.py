"""列卡用例：meta_column 的标注维护 + 编译期定向读取。

业务规则在本层（角色/值域校验），PG 事务边界在本层；repo 只做数据访问，
HTTP 用例组装 VO；编译期方法返回 gates 消费的内部 DTO（ColumnCard 等），
按 name 精确命中，不拉数据源全量列卡。
"""

from __future__ import annotations

from codegenx.ai_service.semantic.column import column_repo
from codegenx.ai_service.semantic.column.column_vo import ColumnOptionVO, ColumnVO
from codegenx.ai_service.semantic.semantic_meta import ColumnCard, QueryWhitelist
from db.postgres.orm_session import session_scope
from shared.exceptions.business_exception import BusinessException
from shared.exceptions.error_code import ErrorCode

# 列语义角色：与 meta_column.role 的 CHECK 约束/注释一致（dimension/measure/time/key/unknown）
_COLUMN_ROLES: set[str] = {"unknown", "dimension", "measure", "time", "key"}


def _check_role(role: str) -> str:
    if role not in _COLUMN_ROLES:
        raise BusinessException(ErrorCode.PARAMS_ERROR, f"非法列角色: {role}")
    return role


def _check_domain(value: object) -> object:
    """值域只接受列表（枚举）或映射（标准值→同义词）。"""
    if value is not None and not isinstance(value, (list, dict)):
        raise BusinessException(ErrorCode.PARAMS_ERROR, "valueDomain 必须是数组或对象")
    return value


# ═══════════════════════════════════════════════════════════
# 管理端
# ═══════════════════════════════════════════════════════════


async def list_table_columns(table_id: int) -> list[ColumnVO]:
    async with session_scope() as db:
        rows = await column_repo.list_table_columns(db, table_id)
    return [
        ColumnVO(
            id=r.id,
            name=r.name,
            data_type=r.data_type,
            comment=r.comment,
            role=r.role,
            default_agg=r.default_agg,
            synonyms=r.synonyms,
            value_domain=r.value_domain,
        )
        for r in rows
    ]


async def list_datasource_columns(datasource_id: int, schema: str = "") -> list[ColumnOptionVO]:
    async with session_scope() as db:
        rows = await column_repo.list_datasource_columns(db, datasource_id, schema)
    return [ColumnOptionVO(name=r.name, role=r.role) for r in rows]


async def update_column(column_id: int, role: str, default_agg: str, synonyms: list[str], value_domain: object) -> None:
    _check_role(role)
    domain = _check_domain(value_domain)
    async with session_scope() as db:
        if not await column_repo.update_column(db, column_id, role, default_agg, synonyms, domain):
            raise BusinessException(ErrorCode.PARAMS_ERROR, f"列不存在: {column_id}")


async def batch_update_columns(
    items: list[tuple[int, str, str, list[str], object]],
) -> int:
    """整表列标注一次事务写入；先在内存校验全部项，避免部分写入。"""
    normalized: list[tuple[int, str, str, list[str], object]] = []
    for column_id, role, default_agg, synonyms, value_domain in items:
        normalized.append((column_id, _check_role(role), default_agg, synonyms, _check_domain(value_domain)))
    async with session_scope() as db:
        for column_id, role, default_agg, synonyms, value_domain in normalized:
            if not await column_repo.update_column(db, column_id, role, default_agg, synonyms, value_domain):
                raise BusinessException(ErrorCode.PARAMS_ERROR, f"列不存在: {column_id}")
    return len(normalized)


# ═══════════════════════════════════════════════════════════
# 编译期定向读取（gates 缓存层调用）
# ═══════════════════════════════════════════════════════════


async def match_cards(datasource_id: int, name: str) -> list[ColumnCard]:
    """按列名/synonym 精确命中（verified 优先），供门禁做名称解析。"""
    async with session_scope() as db:
        return await column_repo.match_by_name(db, datasource_id, name)


async def list_names(datasource_id: int, role: str = "") -> list[str]:
    """候选名清单（歧义提示）：role 为空取全部列名。"""
    async with session_scope() as db:
        return await column_repo.list_names(db, datasource_id, role)


async def list_table_names(datasource_id: int) -> list[str]:
    """已登记表名（识别 intent 是否夹带物理对象名）。"""
    async with session_scope() as db:
        return await column_repo.table_names(db, datasource_id)


async def table_schemas(datasource_id: int) -> dict[str, str]:
    """表名 → schema 名映射（优先表上下文 / 叶子来源反解）。"""
    async with session_scope() as db:
        return await column_repo.table_schemas(db, datasource_id)


async def primary_key(datasource_id: int, schema: str, table: str) -> list[str]:
    """基表主键（明细查询补主键列）。"""
    async with session_scope() as db:
        return await column_repo.primary_key(db, datasource_id, schema, table)


async def query_whitelist(datasource_id: int) -> QueryWhitelist:
    """T3 白名单的列侧部分（关系边侧由 relation service 合并）。"""
    async with session_scope() as db:
        return await column_repo.whitelist(db, datasource_id)


async def freshness_columns(datasource_id: int, tables: list[tuple[str, str]]) -> dict[tuple[str, str], str]:
    """涉及表 → 约定批次列（G4 新鲜度探测目标）。

    新鲜度 = 数据批次时间（update_time/etl_date 等，见 readiness.freshness 约定），
    不是业务时间——维度表没有业务时间列，但批次列每张表都应有（软规定）。
    每表按约定列名优先级取首个命中列（同优先级取列序靠前者）；
    未登记任何约定列的表不出现在结果中（少探不猜）。
    """
    from codegenx.ai_service.semantic.readiness.freshness import FRESHNESS_COLUMN_NAMES

    priority = {name.lower(): idx for idx, name in enumerate(FRESHNESS_COLUMN_NAMES)}
    rows = []
    async with session_scope() as db:
        rows = await column_repo.freshness_column_rows(db, datasource_id, tables)
    best: dict[tuple[str, str], tuple[int, int, str]] = {}
    for r in rows:
        key = (str(r.schema_name or "").strip(), str(r.table_name or "").strip())
        col = str(r.column_name or "").strip()
        if not key[0] or not key[1] or not col:
            continue
        rank = priority.get(col.lower(), len(priority))
        ordinal = int(r.ordinal or 0)
        if key not in best or (rank, ordinal) < (best[key][0], best[key][1]):
            best[key] = (rank, ordinal, col)
    return {key: item[2] for key, item in best.items()}
