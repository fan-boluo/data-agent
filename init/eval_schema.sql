-- ============================================================
-- 评测运行（eval run）落库（PostgreSQL，schema=telemetry）
-- ⚠️ 表结构真源已迁移至 alembic：backend/src/codegenx/ai_service/eval/models.py（Core 声明）
--    + backend/migrations/eval（迁移脚本）。本文件保留为全量初始化参考，
--    日常改表一律走 models.py → alembic revision --autogenerate → upgrade head，
--    用法见 docs/评测设计.md 12.7。
-- 定位：把 ai_service/eval/eval.py 的"命令行四步"变成服务端可触发、可查进度、
--       可对比基线的评测平台（对齐语思"智能体评估"形态）
-- 依赖：init/telemetry_schema.sql（eval_datasets / eval_cases / traces / eval_scores）
-- 使用：psql -f init/eval_schema.sql
--
-- 约定：
--   1. 题集复用 telemetry.eval_datasets / eval_cases，不重复建表
--   2. 一次 run = 一批题的重放 + 评分 + 汇总；逐题为一行 items
--   3. 指标口径与 eval.py 一致（EX / VES / valid_sql），其余维度从 trace 派生
-- ============================================================

CREATE SCHEMA IF NOT EXISTS telemetry;

-- ------------------------------------------------------------
-- 0. eval_dataset_versions / eval_case_versions：题集版本（快照制，P1）
--    发布版本时行级快照题目；run 绑定版本后从快照取题，保证结果可复现
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS telemetry.eval_dataset_versions (
  id          BIGSERIAL    PRIMARY KEY,
  dataset_id  BIGINT       NOT NULL REFERENCES telemetry.eval_datasets(id),
  version_no  INTEGER      NOT NULL,                 -- 题集内版本号（从 1 递增）
  case_count  INTEGER      NOT NULL DEFAULT 0,       -- 快照题目数（含 draft）
  source      TEXT         NOT NULL DEFAULT 'manual',-- 发布来源：manual / import
  remark      TEXT         NOT NULL DEFAULT '',      -- 发布说明
  created_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
  UNIQUE (dataset_id, version_no)
);
COMMENT ON TABLE telemetry.eval_dataset_versions IS '题集版本：发布时快照题目，历史 run 绑定版本后不受题集修订影响';

CREATE TABLE IF NOT EXISTS telemetry.eval_case_versions (
  id              BIGSERIAL    PRIMARY KEY,
  version_id      BIGINT       NOT NULL REFERENCES telemetry.eval_dataset_versions(id) ON DELETE CASCADE,
  case_id         BIGINT       NOT NULL,             -- 原 eval_cases.id（不设外键：题目可删，快照留存）
  case_code       TEXT         NOT NULL DEFAULT '',
  question        TEXT         NOT NULL,
  answer_type     TEXT         NOT NULL DEFAULT 'sql',
  db_name         TEXT         NOT NULL DEFAULT '',
  difficulty      TEXT         NOT NULL DEFAULT '',
  domain          TEXT         NOT NULL DEFAULT '',
  biz_intention   TEXT         NOT NULL DEFAULT '',
  category        JSONB        NOT NULL DEFAULT '[]'::jsonb,
  knowledge_id    JSONB        NOT NULL DEFAULT '[]'::jsonb,
  business_tags   JSONB        NOT NULL DEFAULT '[]'::jsonb,
  tables_used     JSONB        NOT NULL DEFAULT '[]'::jsonb,
  split           TEXT         NOT NULL DEFAULT 'dev',
  status          TEXT         NOT NULL DEFAULT 'draft',
  sql_query       TEXT         NOT NULL DEFAULT '',
  sql_compare     JSONB,
  efficiency      BOOLEAN      NOT NULL DEFAULT FALSE,
  expected_result JSONB,
  text_config     JSONB,
  created_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
  UNIQUE (version_id, case_id)
);
COMMENT ON TABLE telemetry.eval_case_versions IS '题集版本内题目快照：case 全字段 + version_id（不存整包 JSONB）';

-- ------------------------------------------------------------
-- 1. eval_runs：一次评测运行（元信息 + 进度 + 汇总指标）
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS telemetry.eval_runs (
  id              BIGSERIAL    PRIMARY KEY,
  dataset_id      BIGINT       NOT NULL REFERENCES telemetry.eval_datasets(id),
  dataset_version_id BIGINT    REFERENCES telemetry.eval_dataset_versions(id) ON DELETE SET NULL,  -- 绑定版本快照；空=当前草稿
  name            TEXT         NOT NULL DEFAULT '',   -- 运行名（默认 数据集-时间戳）
  status          TEXT         NOT NULL DEFAULT 'pending',  -- pending(待执行)/queued(排队中)/running(执行中)/completed/failed/cancelled
  cancel_requested BOOLEAN     NOT NULL DEFAULT FALSE,  -- 取消标志：running 任务由 worker 在题目间隙检查后终止
  source          TEXT         NOT NULL DEFAULT 'api',      -- api / cli
  baseline_run_id BIGINT       REFERENCES telemetry.eval_runs(id) ON DELETE SET NULL,  -- 对比基线
  limit_count     INTEGER      NOT NULL DEFAULT 0,    -- 本次最多跑几题，0=全量
  case_total      INTEGER      NOT NULL DEFAULT 0,
  case_done       INTEGER      NOT NULL DEFAULT 0,
  case_failed     INTEGER      NOT NULL DEFAULT 0,
  metrics         JSONB        NOT NULL DEFAULT '{}'::jsonb,  -- 6 维汇总 + 失败归类
  report_md       TEXT,                                -- 汇总报告（Markdown，失败归因）
  error           TEXT,
  started_at      TIMESTAMPTZ,
  ended_at        TIMESTAMPTZ,
  created_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
  updated_at      TIMESTAMPTZ  NOT NULL DEFAULT now()
);
COMMENT ON TABLE telemetry.eval_runs IS '一次评测运行：题集快照、进度、6 维汇总指标与 Markdown 报告';
CREATE INDEX IF NOT EXISTS idx_eval_runs_dataset ON telemetry.eval_runs (dataset_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_eval_runs_status  ON telemetry.eval_runs (status, created_at DESC);

-- ------------------------------------------------------------
-- 2. eval_run_items：run 内逐题结果（case × run）
--    评分列与 eval_scores 同口径，另加 trace 派生维度（步数/耗时/工具失败/上下文）
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS telemetry.eval_run_items (
  id             BIGSERIAL    PRIMARY KEY,
  run_id         BIGINT       NOT NULL REFERENCES telemetry.eval_runs(id) ON DELETE CASCADE,
  case_id        BIGINT       NOT NULL REFERENCES telemetry.eval_cases(id),
  trace_id       TEXT,                                  -- 重放产生的 trace（失败可空）
  status         TEXT         NOT NULL DEFAULT 'pending', -- pending/running/done/failed
  ex             DOUBLE PRECISION,
  ves            DOUBLE PRECISION,
  valid_sql      DOUBLE PRECISION,
  category       TEXT         NOT NULL DEFAULT '',       -- 兼容旧字段，新流程写 error_type
  error_type     TEXT         NOT NULL DEFAULT '',       -- 新错误分类（设计 4.6）：response_type_error/syntax_error/...
  detail         TEXT,                                   -- 失败细节（截断）
  steps          INTEGER,                                -- llm span 数（agent 决策步数）
  tool_calls     INTEGER,                                -- 工具调用次数
  tool_failures  INTEGER,                                -- 工具失败次数
  context_usage  DOUBLE PRECISION,                       -- 上下文占用峰值（0~1）
  duration_ms    DOUBLE PRECISION,                       -- 一轮请求耗时
  efficiency     JSONB,                                  -- 计划成本指标（设计 4.4，仅报告）：gold_cost/pred_cost/cost_ratio/cost_flag
  table_recall   JSONB,                                  -- 表召回率（设计 2.7，仅报告）：recall/covered/missing/expected
  error          TEXT,                                   -- 重放/评分阶段异常
  created_at     TIMESTAMPTZ  NOT NULL DEFAULT now(),
  updated_at     TIMESTAMPTZ  NOT NULL DEFAULT now(),
  UNIQUE (run_id, case_id)
);
COMMENT ON TABLE telemetry.eval_run_items IS '评测逐题结果：正确性 + error_type + trace 派生的步数、耗时、工具失败率、上下文占用';
CREATE INDEX IF NOT EXISTS idx_eval_items_run ON telemetry.eval_run_items (run_id, status);

