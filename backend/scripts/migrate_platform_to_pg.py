"""MySQL → PostgreSQL platform schema 一次性数据迁移。

三张表 user / app / app_member 从 MySQL（init/schema.sql）迁入
PG 的 platform schema（init/pg_platform_schema.sql），并补默认业务库授权 app_dataset。

用法（仓库根或 backend 目录执行均可）：
    # 1) 预演（默认，不写库）：只打印统计与校验 SQL
    python scripts/migrate_platform_to_pg.py --dry-run
    # 2) 正式迁移
    python scripts/migrate_platform_to_pg.py --no-dry-run --batch 500
    # 3) 指定 DSN（覆盖 .env）
    python scripts/migrate_platform_to_pg.py --no-dry-run \
        --mysql-dsn 'mysql://user:pwd@host:3306/dataagent' \
        --pg-dsn 'postgresql://user:pwd@host:5432/postgres'

依赖：运行时代码已移除 MySQL 驱动，迁移时临时安装：pip install aiomysql
（asyncpg 已在项目依赖中，无需额外安装。）

安全约定：
  - 默认 dry-run，必须显式 --no-dry-run 才写库；
  - 全部 INSERT 用 ON CONFLICT (id) DO NOTHING，可重复执行；
  - app_member.id 保留原值直插，插完 setval 修正序列；
  - 口令列原样搬运（MD5 算法不变），不做任何改写。
"""

from __future__ import annotations

import argparse
import asyncio
import inspect
import os
import sys
from pathlib import Path
from urllib.parse import quote_plus, unquote, urlsplit

# backend/src 加入 sys.path，复用应用配置（不同 cwd 均可运行）
_BACKEND_DIR = Path(__file__).resolve().parents[1]
_SRC_DIR = _BACKEND_DIR / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

import aiomysql  # noqa: E402  —— 迁移专用，运行时代码已不依赖
import asyncpg  # noqa: E402

from db.postgres.business_client import PUBLIC_DATASETS  # noqa: E402
from shared.config.config import get_settings  # noqa: E402

MYSQL_TABLES = ("user", "app", "app_member")


def _default_mysql_dsn() -> str:
    """MySQL 源 DSN：运行时配置已移除，仅从 MYSQL_DSN 环境变量或 --mysql-dsn 入参取。"""
    dsn = os.getenv("MYSQL_DSN", "")
    if not dsn:
        raise RuntimeError(
            "未配置 MySQL 源 DSN：请通过 --mysql-dsn 或环境变量 MYSQL_DSN 传入 "
            "（形如 mysql://user:pwd@host:3306/dataagent）"
        )
    return dsn


def _default_pg_dsn() -> str:
    s = get_settings()
    return (
        f"postgresql://{quote_plus(s.postgres_user)}:{quote_plus(s.postgres_password)}"
        f"@{s.postgres_host}:{s.postgres_port}/{s.postgres_db}"
    )


async def _close_mysql_conn(conn) -> None:
    """兼容 aiomysql 新旧版本关闭连接（0.2.x 的 close() 同步且无 wait_closed）。"""
    close_result = conn.close()
    if inspect.isawaitable(close_result):
        await close_result
    wait_closed = getattr(conn, "wait_closed", None)
    if callable(wait_closed):
        result = wait_closed()
        if inspect.isawaitable(result):
            await result


def _parse_mysql_dsn(dsn: str) -> dict:
    """把 mysql:// URL 解析成 aiomysql.connect 关键字参数。"""
    parts = urlsplit(dsn)
    return {
        "host": parts.hostname or "127.0.0.1",
        "port": parts.port or 3306,
        "user": unquote(parts.username or ""),
        "password": unquote(parts.password or ""),
        "db": (parts.path or "/").lstrip("/") or "dataagent",
        "charset": "utf8mb4",
    }


async def _fetch_mysql_rows(conn, table: str) -> list[dict]:
    async with conn.cursor(aiomysql.DictCursor) as cur:
        await cur.execute(f"SELECT * FROM `{table}`")  # 表名来自白名单常量，非外部输入
        return await cur.fetchall()


def _to_pg_row(table: str, row: dict) -> tuple:
    """MySQL camelCase 行 → PG snake_case 值元组（列顺序与 INSERT 语句一致）。"""
    if table == "user":
        return (
            row["id"], row["userAccount"], row["userPassword"], row.get("userName"),
            row.get("userProfile"), row["editTime"],
            row["createTime"], row["updateTime"], int(row.get("isDelete") or 0),
        )
    if table == "app":
        return (
            row["id"], row["appName"], row.get("dbName"), row["owner"],
            row["createTime"], row["updateTime"], int(row.get("isDelete") or 0),
        )
    if table == "app_member":
        return (
            int(row["id"]), row["appId"], row["userId"],
            row["createTime"], row["updateTime"], int(row.get("isDelete") or 0),
        )
    raise ValueError(f"未知表: {table}")


INSERT_SQL = {
    "user": (
        'INSERT INTO platform."user" '
        "(id,user_account,user_password,user_name,user_profile,edit_time,create_time,update_time,is_delete) "
        "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9) ON CONFLICT (id) DO NOTHING"
    ),
    "app": (
        "INSERT INTO platform.app (id,app_name,schema_name,owner,create_time,update_time,is_delete) "
        "VALUES ($1,$2,$3,$4,$5,$6,$7) ON CONFLICT (id) DO NOTHING"
    ),
    "app_member": (
        "INSERT INTO platform.app_member (id,app_id,user_id,create_time,update_time,is_delete) "
        "VALUES ($1,$2,$3,$4,$5,$6) ON CONFLICT (id) DO NOTHING"
    ),
}


async def _batch_insert(pg_conn, table: str, rows: list[tuple], batch: int, dry_run: bool) -> int:
    """分批插入，返回影响行数（dry-run 返回将会插入的行数）。"""
    total = 0
    sql = INSERT_SQL[table]
    for start in range(0, len(rows), batch):
        chunk = rows[start : start + batch]
        if dry_run:
            total += len(chunk)
            continue
        await pg_conn.executemany(sql, chunk)
        total += len(chunk)
    return total


async def _seed_app_datasets(pg_conn, app_rows: list[dict], dry_run: bool) -> int:
    """app.dbName 非空的项目补默认授权（按 PUBLIC_DATASETS 全量，存量行为）。"""
    apps_with_db = [r for r in app_rows if (r.get("dbName") or "").strip()]
    if not apps_with_db:
        return 0
    sql = (
        "INSERT INTO platform.app_dataset (app_id,db_name,schema_name,granted_by) "
        "VALUES ($1,$2,$3,$4) ON CONFLICT (app_id,db_name,schema_name) DO NOTHING"
    )
    params = [
        (r["id"], d["db"], d["schema"], "migration")
        for r in apps_with_db
        for d in PUBLIC_DATASETS
    ]
    if dry_run:
        return len(params)
    await pg_conn.executemany(sql, params)
    return len(params)


async def _seed_user_roles(pg_conn, user_rows: list[dict], dry_run: bool) -> int:
    """按 MySQL userRole 回填角色绑定（旧列值 → role_id 1/2）。"""
    if not user_rows:
        return 0
    sql = (
        'INSERT INTO platform.user_role (user_id, role_id) '
        "SELECT u.id, r.id FROM platform.\"user\" u "
        "JOIN platform.role r ON r.role_code = $2 "
        "WHERE u.id = $1 "
        "AND NOT EXISTS (SELECT 1 FROM platform.user_role ur "
        "  WHERE ur.user_id = u.id AND ur.role_id = r.id)"
    )
    params = [
        (r["id"], "admin" if (r.get("userRole") or "user") == "admin" else "user")
        for r in user_rows
        if not r.get("isDelete")
    ]
    if dry_run:
        return len(params)
    await pg_conn.executemany(sql, params)
    return len(params)


async def _verify(pg_conn) -> None:
    """迁移后校验 SQL（只读，dry-run 也执行以展示当前状态）。"""
    checks = {
        "user 行数": 'SELECT count(*) FROM platform."user"',
        "app 行数": "SELECT count(*) FROM platform.app",
        "app_member 行数": "SELECT count(*) FROM platform.app_member",
        "app_dataset 行数": "SELECT count(*) FROM platform.app_dataset",
        "owner 悬挂": (
            'SELECT count(*) FROM platform.app a LEFT JOIN platform."user" u '
            "ON u.id = a.owner WHERE u.id IS NULL"
        ),
        "member 孤儿": (
            "SELECT count(*) FROM platform.app_member m LEFT JOIN platform.app a "
            "ON a.id = m.app_id WHERE a.id IS NULL"
        ),
    }
    print("\n=== 迁移后校验 ===")
    for name, sql in checks.items():
        value = await pg_conn.fetchval(sql)
        flag = "  <-- 应为 0" if ("悬挂" in name or "孤儿" in name) and value else ""
        print(f"  {name}: {value}{flag}")
    print("  抽样登录校验（5 用户）请手工执行：用原账号密码调用 /api/user/login，确认 MD5 口令未变。")


async def run(args: argparse.Namespace) -> None:
    mysql_dsn = args.mysql_dsn or os.getenv("MYSQL_DSN") or _default_mysql_dsn()
    pg_dsn = args.pg_dsn or os.getenv("PG_DSN") or _default_pg_dsn()
    mode = "DRY-RUN（不写库）" if args.dry_run else "正式迁移（写库）"
    print(f"=== 迁移模式: {mode} ===")
    print(f"  MySQL: {mysql_dsn.split('@')[-1]}")
    print(f"  PG   : {pg_dsn.split('@')[-1]}")

    # 读 MySQL 三表
    mysql_conn = await aiomysql.connect(**_parse_mysql_dsn(mysql_dsn))
    try:
        data = {table: await _fetch_mysql_rows(mysql_conn, table) for table in MYSQL_TABLES}
    finally:
        await _close_mysql_conn(mysql_conn)

    for table in MYSQL_TABLES:
        print(f"  MySQL {table}: {len(data[table])} 行")

    # 写 PG
    pg_conn = await asyncpg.connect(pg_dsn)
    try:
        stats = {}
        for table in MYSQL_TABLES:
            rows = [_to_pg_row(table, r) for r in data[table]]
            stats[table] = await _batch_insert(pg_conn, table, rows, args.batch, args.dry_run)
        stats["app_dataset"] = await _seed_app_datasets(pg_conn, data["app"], args.dry_run)
        stats["user_role"] = await _seed_user_roles(pg_conn, data["user"], args.dry_run)

        print("\n=== 写入统计 ===")
        for table, count in stats.items():
            print(f"  {table}: {count} 行" + ("（预计）" if args.dry_run else "（已写）"))

        if not args.dry_run:
            # app_member.id 保留原值直插后修正 IDENTITY 序列
            max_id = await pg_conn.fetchval("SELECT coalesce(max(id),0) FROM platform.app_member")
            await pg_conn.execute(
                "SELECT setval(pg_get_serial_sequence('platform.app_member','id'), $1, true)", max_id
            )
            print(f"  app_member 序列已 setval → {max_id}")

        await _verify(pg_conn)
    finally:
        await pg_conn.close()

    print("\n迁移完成。" + ("（dry-run，未写库；确认无误后加 --no-dry-run）" if args.dry_run else ""))


def main() -> None:
    parser = argparse.ArgumentParser(description="MySQL → PostgreSQL platform schema 数据迁移")
    parser.add_argument(
        "--dry-run", dest="dry_run", action="store_true", default=True,
        help="只预演不写库（默认）",
    )
    parser.add_argument(
        "--no-dry-run", dest="dry_run", action="store_false",
        help="真正写入 PG",
    )
    parser.add_argument("--batch", type=int, default=500, help="批量插入大小（默认 500）")
    parser.add_argument("--mysql-dsn", default=None, help="MySQL DSN（覆盖 .env）")
    parser.add_argument("--pg-dsn", default=None, help="PostgreSQL DSN（覆盖 .env）")
    args = parser.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
