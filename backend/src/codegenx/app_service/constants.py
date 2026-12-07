"""业务库数据集目录与 DSN 解析（app_service 域级常量）。

PUBLIC_DATASETS 是公共数据集全集：既是建项目时的默认授权依据，也是各数据集
专属只读账号的连接信息来源。运行时的问答白名单 =
platform.app_dataset（项目授权）∩ PUBLIC_SCHEMAS，
见 codegenx.app_service.dataset.service.resolve_allowed_schemas。

口令以 env:VAR / enc: 密文 / 明文保存，只在 backend/.env 或密文中出现，不落明文到代码库。
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote_plus

from shared.utils.secret import decrypt_secret

# ----------------------数据源与库绑定--------------------
# 所有用户项目共用同一个 PG 数据库，每个项目一个 schema
ANALYSIS_DB = "analysis"

# 公共数据集（所有用户可见），agent 仅基于这些公共库做问答
# db 即 PG database 名（与语义层 meta_datasource.name 一致），schema 为该库下的业务 schema
# user/password 为该数据集专属只读账号（各账号仅能读各自 schema，最小权限）：
#   business.car_biz   → boluo
#   business.dvdrental → boluoye
#   tpcds_sf1.public   → boluopi
PUBLIC_DATASETS: list[dict[str, Any]] = [
    {
        "db": "business",
        "schema": "car_biz",
        "label": "车辆业务库（car_biz）",
        "host": "127.0.0.1",
        "port": 5432,
        "user": "boluo",
        "password": "env:DS_PWD_CAR_BIZ",
    },
    {
        "db": "business",
        "schema": "dvdrental",
        "label": "DVD 租赁库（dvdrental）",
        "host": "127.0.0.1",
        "port": 5432,
        "user": "boluoye",
        "password": "env:DS_PWD_DVD",
    },
    {
        "db": "tpcds_sf1",
        "schema": "public",
        "label": "TPC-DS SF1 数仓",
        "host": "127.0.0.1",
        "port": 5432,
        "user": "boluopi",
        "password": "env:DS_PWD_TPCDS",
    },
]



# 完整数据集标识 "db.schema"（current_db / dbName 统一用这个形态）。
# 注意：本常量是「公共全集 + 默认种子」，不再是唯一白名单。
# 运行时问答白名单 = platform.app_dataset（项目授权）∩ PUBLIC_SCHEMAS，
# 见 codegenx.app_service.dataset.service.resolve_allowed_schemas。
PUBLIC_SCHEMAS: list[str] = [f"{d['db']}.{d['schema']}" for d in PUBLIC_DATASETS]


def get_dataset_config(db: str, schema: str = "") -> dict[str, Any] | None:
    """按 db(+schema) 精确匹配 PUBLIC_DATASETS，取该数据集专属账号配置。

    - schema 非空：精确匹配 db+schema（同库不同 schema 用不同账号的关键）；
    - schema 为空：取该库首条（兼容旧调用方只传库名的场景）。
    """
    if schema:
        return next(
            (d for d in PUBLIC_DATASETS if d["db"] == db and d["schema"] == schema), None
        )
    return next((d for d in PUBLIC_DATASETS if d["db"] == db), None)


def build_dataset_dsn(dataset: dict[str, Any], db: str | None = None) -> str:
    """把一条数据集配置拼成 DSN；口令经 decrypt_secret 解析（enc:/env:/明文）。

    env:/enc: 解析后为空时抛错，避免拼出 user:@host 的静默失败连接。
    """
    password = decrypt_secret(str(dataset.get("password") or ""))
    if not password:
        raise RuntimeError(
            f"数据集 {dataset['db']}.{dataset['schema']} 的口令为空："
            f"请检查 backend/.env 中 {dataset['password']} 对应的环境变量"
        )
    return (
        f"postgresql://{quote_plus(str(dataset['user']))}:{quote_plus(password)}"
        f"@{dataset['host']}:{dataset['port']}/{db or dataset['db']}"
    )


def get_public_dsn(db: str, schema: str = "") -> str:
    """按 db(+schema) 取业务库 DSN；未登记返回空串。

    schema 非空时按 db+schema 精确匹配专属账号，避免同库多 schema 串账号。
    """
    dataset = get_dataset_config(db, schema)
    if dataset is None:
        return ""
    return build_dataset_dsn(dataset, db)


def get_public_db(value: str) -> str:
    """取数据集所属库（PG database 名）。

    'business.car_biz' → 'business'；裸库名 'business' 原样返回；空值返回空串。
    """
    raw = str(value or "").strip()
    if not raw:
        return ""
    return raw.split(".", 1)[0]


def get_schema_from_db(value: str) -> str:
    """取数据集对应的 schema。

    完整值 'business.car_biz' 取后缀；裸库名 'business' 取 PUBLIC_DATASETS 中该库
    首条配置的 schema；未登记的库返回空串。
    """
    raw = str(value or "").strip()
    if not raw:
        return ""
    if "." in raw:
        return raw.split(".", 1)[1]
    return next((d["schema"] for d in PUBLIC_DATASETS if d["db"] == raw), "")


def resolve_db_schema(db_name: str) -> tuple[str, str]:
    """解析 db 字段 → (datasource, schema)。

    题集 db 字段是完整 'datasource.schema'（如 business.car_biz）；旧 --db 覆盖可能只传
    裸 datasource。datasource 即 PG database 名，schema 取 '.' 之后部分；裸值时从
    PUBLIC_DATASETS 反查（取首条匹配），查不到返回空串。
    """
    if not db_name:
        return "", ""
    return get_public_db(db_name), get_schema_from_db(db_name)
