"""数据集语义层采集脚本：把 PG 库 catalog 落到 semantic schema。

用法示例：
  # 采集单个数据集（datasource 名默认等于库名）
  python scripts/collector/crawl_dataset.py --db tpcds_sf1

  # 指定数据源名与说明
  python scripts/collector/crawl_dataset.py --db business --description "DVD 租赁示例库"

  # 采集 db.postgres.business_client.PUBLIC_DATASETS 中配置的全部公共数据集
  python scripts/collector/crawl_dataset.py --all

  # 跳过向量化（仅采集结构化元数据）
  python tscripts/collectorests/crawl_dataset.py --db tpcds_sf1 --no-embed
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from urllib.parse import quote_plus

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from codegenx.ai_service.semantic.catalog.pg_crawler import crawl
from db.postgres.business_client import PUBLIC_DATASETS, get_biz_dsn
from shared.config.config import get_settings


def _dsn(database: str, schema: str = "") -> str:
    """目标库 DSN：按 db(+schema) 取 PUBLIC_DATASETS 专属账号，未登记显式报错。

    同库多 schema 用不同账号时，必须传 schema 才能取对账号；不传时取该库首条（兼容旧行为）。
    """
    dsn = get_biz_dsn(database, schema)
    if dsn:
        return dsn
    s = get_settings()
    return (
        f"postgresql://{quote_plus(s.postgres_user)}:{quote_plus(s.postgres_password)}"
        f"@{s.postgres_host}:{s.postgres_port}/{database}"
    )


async def _crawl_one(
    database: str,
    name: str,
    description: str,
    domain: str,
    embed: bool,
    schemas: list[str] | None = None,
) -> None:
    # 采集账号按 schema 精确取（多 schema 时取首条账号兜底，通常配合 --schema 或 --all 使用）
    dsn_schema = schemas[0] if schemas else ""
    print(f"\n>>> 采集 {database}（datasource={name}, schemas={schemas or '全部'}）...")
    summary = await crawl(
        name,
        _dsn(database, dsn_schema),
        description=description,
        domain=domain,
        embed=embed,
        schemas=schemas,
    )
    print("采集摘要:", summary)


async def _run(args: argparse.Namespace) -> int:
    if args.all:
        # PUBLIC_DATASETS 已按库与 schema 分开配置，逐条采集避免整库扫入无关 schema
        for item in PUBLIC_DATASETS:
            await _crawl_one(
                item["db"],
                item["db"],
                item["label"],
                args.domain,
                not args.no_embed,
                [item["schema"]],
            )
        return 0

    if not args.db:
        print("缺少 --db 或 --all", file=sys.stderr)
        return 2

    schemas = [s.strip() for s in (args.schema or "").split(",") if s.strip()]
    await _crawl_one(
        args.db,
        args.name or args.db,
        args.description,
        args.domain,
        not args.no_embed,
        schemas or None,
    )
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="采集 PG 数据集 catalog 到 semantic schema")
    parser.add_argument("--db", help="目标 PG 库名")
    parser.add_argument("--name", help="数据源名（语义层 meta_datasource.name，默认等于 --db）")
    parser.add_argument("--description", default="", help="数据源说明")
    parser.add_argument("--domain", default="", help="主题域（如 销售/会员）")
    parser.add_argument("--no-embed", action="store_true", help="跳过表卡向量化")
    parser.add_argument("--schema", default="", help="只采集指定 schema（逗号分隔，默认全部）")
    parser.add_argument("--all", action="store_true", help="采集 PUBLIC_DATASETS 中全部公共数据集")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(_run(args)))


if __name__ == "__main__":
    main()
