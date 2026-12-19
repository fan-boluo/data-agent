"""业务数据集目录（唯一真源）：数据集身份与展示信息，不含连接执行。

DatasetConfig 登记每个公共数据集的库/schema/展示名与专属只读账号信息；
连接串解析（解密 + build_dsn）、连接池与查询执行在 business_client。
app_service / ai_service / gateway 的数据集白名单、展示名反查一律读本目录，
业务库元数据采集（semantic.collection）也从这里出发。

未登记的数据集显式报错，不回退到系统库账号，避免账号混用。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class BizDatasetConfig:
    """一个公共业务数据集（db + schema 粒度，专属只读账号）。"""

    db: str  # PG database 名
    schema: str  # 该库下的业务 schema
    label: str  # 展示名
    host: str
    port: int
    user: str  # 数据集专属只读账号，仅能读对应 schema
    password_ref: str  # 口令引用（如 env:DS_PWD_CAR_BIZ），解密在连接层
    domain: str = ""  # 主题域（写入 semantic.meta_schema.domain，供检索路由）

    @property
    def full_name(self) -> str:
        """'business.car_biz' 形态，即问答链路 datasource 的取值。"""
        return f"{self.db}.{self.schema}"


# 公共数据集（所有用户可见），agent 仅基于这些公共库做问答。
# 同一 db 可登记多个 schema，各自带专属只读账号（同库多 schema 不串账号）。
PUBLIC_DATASETS: tuple[BizDatasetConfig, ...] = (
    BizDatasetConfig(
        db="business",
        schema="car_biz",
        label="车辆业务库（car_biz）",
        host="127.0.0.1",
        port=5432,
        user="boluo",
        password_ref="env:DS_PWD_CAR_BIZ",
        domain="车辆业务",
    ),
    BizDatasetConfig(
        db="business",
        schema="dvdrental",
        label="DVD 租赁库（dvdrental）",
        host="127.0.0.1",
        port=5432,
        user="boluoye",
        password_ref="env:DS_PWD_DVD",
        domain="租赁",
    ),
    BizDatasetConfig(
        db="tpcds_sf1",
        schema="public",
        label="TPC-DS SF1 数仓",
        host="127.0.0.1",
        port=5432,
        user="boluopi",
        password_ref="env:DS_PWD_TPCDS",
        domain="数仓",
    ),
)

# 'db.schema' 白名单（问答链路 available_ds 取值），保持登记顺序
PUBLIC_SCHEMAS: list[str] = [d.full_name for d in PUBLIC_DATASETS]


def list_datasets() -> list[BizDatasetConfig]:
    """全部登记数据集（保持登记顺序）。"""
    return list(PUBLIC_DATASETS)


def get_dataset(db: str, schema: str = "") -> BizDatasetConfig | None:
    """按 db(+schema) 精确匹配；schema 为空取该库首条（兼容裸库名调用）。"""
    if schema:
        return next((d for d in PUBLIC_DATASETS if d.db == db and d.schema == schema), None)
    return next((d for d in PUBLIC_DATASETS if d.db == db), None)


def resolve(value: str) -> BizDatasetConfig | None:
    """'business.car_biz' → 精确匹配；裸库名 'business' → 该库首条；未登记返回 None。"""
    raw = str(value or "").strip()
    if not raw:
        return None
    if "." in raw:
        db_name_part, _, schema_part = raw.partition(".")
        return get_dataset(db_name_part, schema_part)
    return get_dataset(raw)


def list_schemas_of(db: str) -> list[BizDatasetConfig]:
    """同一 database 下登记的全部 schema（保持登记顺序）。"""
    return [d for d in PUBLIC_DATASETS if d.db == db]


def ds_parts(value: str) -> tuple[str, str]:
    """数据集全名 'db.schema' → (datasource 库名, schema 名)——全链路唯一拆装口径。

    已登记名按目录精确解析；裸库名回退该库首个登记 schema；未登记值按字符串原样拆，
    交由下游语义层判定（不在此猜库、不回退系统库账号）。
    """
    raw = str(value or "").strip()
    if not raw:
        return "", ""
    cfg = resolve(raw)
    if cfg:
        return cfg.db, cfg.schema
    return raw.partition(".")[0], raw.partition(".")[2]


def db_name(value: str) -> str:
    """数据集全名 → datasource 库名（ds_parts 的 db 位）。"""
    return ds_parts(value)[0]


def schema_name(value: str) -> str:
    """数据集全名 → schema 名（ds_parts 的 schema 位）。"""
    return ds_parts(value)[1]


def normalize_table(raw: str, *, datasource: str = "") -> tuple[str, str]:
    """模型回传的表引用 → (schema, 表名)；datasource 不向模型开放，仅用于消歧剥离。

    兼容 table / schema.table / datasource.schema.table：首段等于当前 datasource 时
    视为库名前缀剥掉（模型常原样回传 current_ds 或拿库名当表限定），余下按
    schema.table / table 解释。db/schema 身份知识统一收在 dataset_catalog。
    """
    parts = [p for p in str(raw or "").split(".") if p]
    if len(parts) >= 2 and datasource and parts[0] == datasource:
        parts = parts[1:]
    if len(parts) == 2:
        return parts[0], parts[1]
    return "", (parts[0] if parts else "")
