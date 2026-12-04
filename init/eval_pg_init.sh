#!/usr/bin/env bash
# 评测环境 PG 一键初始化（postgres 官方镜像 entrypoint 调用）。
# 注意：init/*.sql 字母序自动执行会把 eval_schema 排在 telemetry 之前（外键依赖颠倒），
# 且 schema.sql/seed.sql 是 MySQL 脚本，故这里不挂载 .sql 自动执行，统一用本脚本按显式顺序灌库。
set -euo pipefail

PSQL="psql -v ON_ERROR_STOP=1 --username ${POSTGRES_USER} --dbname ${POSTGRES_DB}"

# ── meta 库（$POSTGRES_DB，默认 postgres）：PG 侧 schema 按依赖顺序 ──
$PSQL -f /init-sql/params_schema.sql       # agent schema（平台工具表）
$PSQL -f /init-sql/pg_memory_schema.sql    # agent schema（记忆表，先于 pg_seed 建表）
$PSQL -f /init-sql/pg_seed.sql             # agent.tool 初始化数据
$PSQL -f /init-sql/semantic_schema.sql     # semantic schema（语义层元数据）
$PSQL -f /init-sql/telemetry_schema.sql    # telemetry schema（trace / eval_scores / eval_cases）
$PSQL -f /init-sql/eval_schema.sql         # telemetry schema（eval_runs，外键依赖 telemetry）

# ── 业务库 business：评测题集执行环境（LiveSQLBench 式容器化数据源）──
DB_EXISTS=$($PSQL -tAc "SELECT 1 FROM pg_database WHERE datname='business'")
if [ "${DB_EXISTS}" != "1" ]; then
  $PSQL -c "CREATE DATABASE business"
fi
PSQL_BIZ="psql -v ON_ERROR_STOP=1 --username ${POSTGRES_USER} --dbname business"
$PSQL_BIZ -f /init-sql/car_biz/create_car_biz.sql       # car_biz schema 建表（20 张表）
$PSQL_BIZ -f /init-sql/car_biz/seed_car_biz_data.sql    # 种子数据

echo "[eval-pg-init] done: meta schemas + business.car_biz ready"
