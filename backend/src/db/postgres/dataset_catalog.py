"""业务数据集目录（唯一真源）：数据集身份与展示信息，不含连接执行。

BizDatasetConfig 登记每个公共数据集的库/schema/展示名与专属只读账号信息；
连接串解析（解密 + build_dsn）、连接池与查询执行在 business_client。
app_service / ai_service / gateway 的数据集白名单、展示名反查一律读本目录，
业务库元数据采集（semantic.collection）也从这里出发。

未登记的数据集显式报错，不回退到系统库账号，避免账号混用。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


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

    @property
    def parts(self) -> tuple[str, str]:
        """(datasource 库名, schema)，供检索/执行层直接使用。"""
        return self.db, self.schema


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


def resolve(value: Any) -> BizDatasetConfig | None:
    """任意边界值 → 目录配置对象（全模块唯一解析入口）。

    配置对象原样返回；'db.schema' 精确匹配；裸库名取该库首条；未登记/空值 None。
    """
    if isinstance(value, BizDatasetConfig):
        return value
    raw = str(value or "").strip()
    if not raw:
        return None
    db, _, schema = raw.partition(".")
    return next(
        (d for d in PUBLIC_DATASETS if d.db == db and (not schema or d.schema == schema)),
        None,
    )
