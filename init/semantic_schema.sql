-- ============================================================
-- 语义层元数据（PostgreSQL，schema=semantic）
-- 定位：自然语言数据分析的“数据地图”真源，检索与关系遍历同库完成
-- 依赖：PostgreSQL 13+ / pgvector / pg_trgm
-- 使用：psql -f init/semantic_schema.sql
--
-- 约定：
--   1. 业务库以只读方式接入，连接串不落本库（dsn_secret_ref 存配置引用）
--   2. embedding 维度必须与 backend/config.json 的 embedding.dimensions 一致（默认 512）
--   3. status: draft=未审核（不参与自动召回）/ verified=可召回 / deprecated=下架
--   4. 关系边是“无向”的：查询时按 from_table_id / to_table_id 双向遍历
-- ============================================================

CREATE SCHEMA IF NOT EXISTS semantic;
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- 幂等补齐向量列：扩展被重装（DROP EXTENSION CASCADE）后旧表会丢失 embedding 列，
-- 仅靠 CREATE TABLE IF NOT EXISTS 无法恢复，故显式补列（列已存在时跳过）。
ALTER TABLE IF EXISTS semantic.meta_table
  ADD COLUMN IF NOT EXISTS embedding vector(512);
ALTER TABLE IF EXISTS semantic.meta_column
  ADD COLUMN IF NOT EXISTS embedding vector(512);
ALTER TABLE IF EXISTS semantic.meta_metric
  ADD COLUMN IF NOT EXISTS embedding vector(512);
ALTER TABLE IF EXISTS semantic.meta_verified_query
  ADD COLUMN IF NOT EXISTS embedding vector(512);

-- ------------------------------------------------------------
-- 1. 数据源注册（跨集市/跨库的入口）
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS semantic.meta_datasource (
  id             BIGSERIAL PRIMARY KEY,
  name           TEXT        NOT NULL UNIQUE,
  dialect        TEXT        NOT NULL DEFAULT 'postgres',
  dsn_secret_ref TEXT        NOT NULL DEFAULT '',
  description    TEXT        NOT NULL DEFAULT '',
  enabled        BOOLEAN     NOT NULL DEFAULT TRUE,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
COMMENT ON TABLE semantic.meta_datasource IS '数据源注册表（name 是工具参数 datasource 的取值）';

-- ------------------------------------------------------------
-- 2. schema / 主题域
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS semantic.meta_schema (
  id            BIGSERIAL PRIMARY KEY,
  datasource_id BIGINT      NOT NULL REFERENCES semantic.meta_datasource(id) ON DELETE CASCADE,
  name          TEXT        NOT NULL,
  domain        TEXT        NOT NULL DEFAULT '',
  description   TEXT        NOT NULL DEFAULT '',
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (datasource_id, name)
);
COMMENT ON TABLE semantic.meta_schema IS '库内 schema，domain 用于主题域路由（如 销售/会员/库存）';

-- ------------------------------------------------------------
-- 3. 表卡：检索召回的主单元
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS semantic.meta_table (
  id          BIGSERIAL PRIMARY KEY,
  schema_id   BIGINT      NOT NULL REFERENCES semantic.meta_schema(id) ON DELETE CASCADE,
  name        TEXT        NOT NULL,
  comment     TEXT        NOT NULL DEFAULT '',
  business_desc TEXT      NOT NULL DEFAULT '',
  grain       TEXT        NOT NULL DEFAULT '',
  primary_key TEXT[]      NOT NULL DEFAULT '{}',
  row_estimate BIGINT     NOT NULL DEFAULT 0,
  tags        TEXT[]      NOT NULL DEFAULT '{}',
  owner       TEXT        NOT NULL DEFAULT '',
  status      TEXT        NOT NULL DEFAULT 'draft'
              CHECK (status IN ('draft', 'verified', 'deprecated')),
  source_hash TEXT        NOT NULL DEFAULT '',
  embedding   vector(512),
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (schema_id, name)
);
COMMENT ON TABLE semantic.meta_table IS '表卡：业务含义/粒度/主键/主题域标签，召回单元';
COMMENT ON COLUMN semantic.meta_table.grain IS '粒度：一行数据代表什么（人工或建模阶段补全）';

CREATE INDEX IF NOT EXISTS idx_meta_table_ds
  ON semantic.meta_table (schema_id);
CREATE INDEX IF NOT EXISTS idx_meta_table_name_trgm
  ON semantic.meta_table USING gin (name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_meta_table_desc_trgm
  ON semantic.meta_table USING gin (business_desc gin_trgm_ops);
-- 向量索引：pgvector>=0.5 用 HNSW；老版本请改成 ivfflat (lists=100)
CREATE INDEX IF NOT EXISTS idx_meta_table_embedding
  ON semantic.meta_table USING hnsw (embedding vector_cosine_ops)
  WITH (m = 16, ef_construction = 64);

-- ------------------------------------------------------------
-- 4. 列卡
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS semantic.meta_column (
  id            BIGSERIAL PRIMARY KEY,
  table_id      BIGINT      NOT NULL REFERENCES semantic.meta_table(id) ON DELETE CASCADE,
  name          TEXT        NOT NULL,
  ordinal       INT         NOT NULL DEFAULT 0,
  data_type     TEXT        NOT NULL DEFAULT '',
  nullable      BOOLEAN     NOT NULL DEFAULT TRUE,
  comment       TEXT        NOT NULL DEFAULT '',
  business_desc TEXT        NOT NULL DEFAULT '',
  synonyms      TEXT[]      NOT NULL DEFAULT '{}',
  is_pii        BOOLEAN     NOT NULL DEFAULT FALSE,
  cardinality   BIGINT      NOT NULL DEFAULT 0,
  sample_values JSONB,
  embedding     vector(512),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (table_id, name)
);
COMMENT ON TABLE semantic.meta_column IS '列卡：业务含义/同义词/枚举值/是否敏感字段';

CREATE INDEX IF NOT EXISTS idx_meta_column_name_trgm
  ON semantic.meta_column USING gin (name gin_trgm_ops);

-- ------------------------------------------------------------
-- 5. 关系边（JOIN 路径）
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS semantic.meta_relation (
  id            BIGSERIAL PRIMARY KEY,
  datasource_id BIGINT      NOT NULL REFERENCES semantic.meta_datasource(id) ON DELETE CASCADE,
  from_table_id BIGINT      NOT NULL REFERENCES semantic.meta_table(id) ON DELETE CASCADE,
  to_table_id   BIGINT      NOT NULL REFERENCES semantic.meta_table(id) ON DELETE CASCADE,
  from_columns  TEXT[]      NOT NULL DEFAULT '{}',
  to_columns    TEXT[]      NOT NULL DEFAULT '{}',
  rel_type      TEXT        NOT NULL DEFAULT 'inferred'
                CHECK (rel_type IN ('fk', 'declared', 'inferred', 'mined')),
  confidence    REAL        NOT NULL DEFAULT 0.5,
  provenance    TEXT        NOT NULL DEFAULT '',
  verified      BOOLEAN     NOT NULL DEFAULT FALSE,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
COMMENT ON TABLE semantic.meta_relation IS '表间关系边：fk=外键 / declared=语义模型声明 / inferred=命名推断 / mined=查询日志挖掘';
COMMENT ON COLUMN semantic.meta_relation.confidence IS '0~1，供模型判断 JOIN 可信度';

CREATE INDEX IF NOT EXISTS idx_meta_relation_from
  ON semantic.meta_relation (datasource_id, from_table_id);
CREATE INDEX IF NOT EXISTS idx_meta_relation_to
  ON semantic.meta_relation (datasource_id, to_table_id);
CREATE UNIQUE INDEX IF NOT EXISTS uk_meta_relation_edge
  ON semantic.meta_relation (from_table_id, to_table_id, rel_type, provenance);

-- ------------------------------------------------------------
-- 6. 指标卡（业务口径）
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS semantic.meta_metric (
  id             BIGSERIAL PRIMARY KEY,
  datasource_id  BIGINT      NOT NULL REFERENCES semantic.meta_datasource(id) ON DELETE CASCADE,
  name           TEXT        NOT NULL,
  synonyms       TEXT[]      NOT NULL DEFAULT '{}',
  definition     TEXT        NOT NULL DEFAULT '',
  expression     JSONB       NOT NULL DEFAULT '{}'::jsonb,
  default_filters TEXT       NOT NULL DEFAULT '',
  grain          TEXT        NOT NULL DEFAULT '',
  dimensions     TEXT[]      NOT NULL DEFAULT '{}',
  owner          TEXT        NOT NULL DEFAULT '',
  version        INT         NOT NULL DEFAULT 1,
  status         TEXT        NOT NULL DEFAULT 'draft'
                 CHECK (status IN ('draft', 'verified', 'deprecated')),
  embedding      vector(512),
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (datasource_id, name)
);
COMMENT ON TABLE semantic.meta_metric IS '指标卡：口径定义 + 结构化度量 + 可下钻维度（指标即代码）';
COMMENT ON COLUMN semantic.meta_metric.expression IS
  '结构化度量定义 {field, aggregator, additive}，非 SQL 文本（aggregator ∈ SUM/COUNT/COUNT_DISTINCT/AVG/MAX/MIN）';

CREATE INDEX IF NOT EXISTS idx_meta_metric_name_trgm
  ON semantic.meta_metric USING gin (name gin_trgm_ops);

-- ------------------------------------------------------------
-- 7. 已验证问答（few-shot 召回，提升准确率最快的手段）
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS semantic.meta_verified_query (
  id            BIGSERIAL PRIMARY KEY,
  datasource_id BIGINT      NOT NULL REFERENCES semantic.meta_datasource(id) ON DELETE CASCADE,
  question      TEXT        NOT NULL,
  sql           TEXT        NOT NULL,
  result_summary TEXT       NOT NULL DEFAULT '',
  verified_by   TEXT        NOT NULL DEFAULT '',
  embedding     vector(512),
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
COMMENT ON TABLE semantic.meta_verified_query IS '已验证问答对：按问题语义召回做 few-shot，仅人工确认后入库';

CREATE INDEX IF NOT EXISTS idx_meta_vq_question_trgm
  ON semantic.meta_verified_query USING gin (question gin_trgm_ops);

-- ------------------------------------------------------------
-- 8. 契约层字段补齐（docs/问答设计.md §2.1、§5.2）
-- ------------------------------------------------------------
-- 指标默认时间字段：时间语义与自动补全的依据
ALTER TABLE IF EXISTS semantic.meta_metric
  ADD COLUMN IF NOT EXISTS default_time_field TEXT NOT NULL DEFAULT '';
COMMENT ON COLUMN semantic.meta_metric.default_time_field IS
  '指标默认时间字段（逻辑列名），用于时间过滤与缺失时间时的自动补全';

-- 指标归属 schema：管理端按「选择模式」筛选指标卡，空串表示未归类
ALTER TABLE IF EXISTS semantic.meta_metric
  ADD COLUMN IF NOT EXISTS schema_name TEXT NOT NULL DEFAULT '';
COMMENT ON COLUMN semantic.meta_metric.schema_name IS
  '指标归属的 schema（选择模式），用于管理端筛选';

-- 列角色与值域：门禁 G3/G5 的依据
ALTER TABLE IF EXISTS semantic.meta_column
  ADD COLUMN IF NOT EXISTS role TEXT NOT NULL DEFAULT 'unknown',
  ADD COLUMN IF NOT EXISTS default_agg TEXT,
  ADD COLUMN IF NOT EXISTS value_domain JSONB;
COMMENT ON COLUMN semantic.meta_column.role IS
  '列语义角色（非权限角色）：dimension=分组维度 / measure=度量 / time=时间 / key=主键外键 / unknown=未标注';
DO $do$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'meta_column_role_check') THEN
    ALTER TABLE semantic.meta_column ADD CONSTRAINT meta_column_role_check
      CHECK (role IN ('dimension', 'measure', 'time', 'key', 'unknown'));
  END IF;
END
$do$;
COMMENT ON COLUMN semantic.meta_column.default_agg IS
  '度量列默认聚合（如 sum/avg/count），仅在指标表达式缺省时参考';
COMMENT ON COLUMN semantic.meta_column.value_domain IS
  '值域：["A","B"] 或 {"标准值":["同义词"]}，用于过滤值校验与归一';

-- ------------------------------------------------------------
-- 9. 查询契约（编译产物 + 门禁报告，§2.5）
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS semantic.query_contract (
  id                 BIGSERIAL PRIMARY KEY,
  user_id            TEXT        NOT NULL DEFAULT '',
  app_id             TEXT        NOT NULL DEFAULT '',
  session_id         TEXT        NOT NULL DEFAULT '',
  turn_id            TEXT        NOT NULL DEFAULT '',
  datasource_id      BIGINT,
  datasource         TEXT        NOT NULL DEFAULT '',
  intent_json        JSONB       NOT NULL DEFAULT '{}'::jsonb,
  contract_json      JSONB       NOT NULL DEFAULT '{}'::jsonb,
  resolved_sql       TEXT        NOT NULL DEFAULT '',
  params             JSONB       NOT NULL DEFAULT '[]'::jsonb,
  result_fingerprint TEXT        NOT NULL DEFAULT '',
  status             TEXT        NOT NULL DEFAULT 'compiled'
                     CHECK (status IN ('compiled', 'rejected', 'fallback')),
  error_code         TEXT        NOT NULL DEFAULT '',
  gate_report        JSONB       NOT NULL DEFAULT '[]'::jsonb,
  created_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);
COMMENT ON TABLE semantic.query_contract IS
  '查询契约：intent/归一化结果/确定性 SQL/参数/指纹；rejected 行用于失败回放';
COMMENT ON COLUMN semantic.query_contract.turn_id IS '轮次标识，当前以 request_id 填充';
COMMENT ON COLUMN semantic.query_contract.result_fingerprint IS '执行后回写的结果指纹，供一致性回归';

CREATE INDEX IF NOT EXISTS idx_query_contract_session
  ON semantic.query_contract (session_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_query_contract_ds
  ON semantic.query_contract (datasource, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_query_contract_status
  ON semantic.query_contract (status, created_at DESC);

-- ------------------------------------------------------------
-- 10. 结果快照（执行事实，§7.1、§11.2）
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS semantic.query_snapshot (
  id                 BIGSERIAL PRIMARY KEY,
  turn_id            TEXT        NOT NULL DEFAULT '',
  contract_id        BIGINT      NOT NULL
                     REFERENCES semantic.query_contract(id) ON DELETE CASCADE,
  row_count          INT         NOT NULL DEFAULT 0,
  data_version       TEXT        NOT NULL DEFAULT '',
  result_fingerprint TEXT        NOT NULL DEFAULT '',
  result_ref         TEXT        NOT NULL DEFAULT '',
  created_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);
COMMENT ON TABLE semantic.query_snapshot IS
  '执行快照：契约执行结果的行数/数据版本/指纹，支撑口径一致性与回归比对';

CREATE INDEX IF NOT EXISTS idx_query_snapshot_contract
  ON semantic.query_snapshot (contract_id);
CREATE INDEX IF NOT EXISTS idx_query_snapshot_turn
  ON semantic.query_snapshot (turn_id, created_at DESC);

-- ------------------------------------------------------------
-- 11. 指标卡语义扩展（docs/语义层设计.md §3；迁移 0008 同步）
-- ------------------------------------------------------------
-- 约定：时间字段沿用 default_time_field、维度沿用 dimensions、
--       固定过滤沿用 default_filters、别名沿用 synonyms，不另起同义列
-- expression 由自由 SQL 文本升级为结构化度量对象（语义层设计.md §3）：
--   {field, aggregator(SUM/COUNT/COUNT_DISTINCT/AVG/MAX/MIN), additive}
-- 空库直接转换；若历史库存过 SQL 文本，无法自动翻译为结构化对象，统一落 '{}' 由运营重录。
-- DO 块先判类型，保证脚本可重复执行。
DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
     WHERE table_schema = 'semantic' AND table_name = 'meta_metric'
       AND column_name = 'expression' AND data_type = 'text'
  )   THEN
    ALTER TABLE semantic.meta_metric ALTER COLUMN expression DROP DEFAULT;
    ALTER TABLE semantic.meta_metric
      ALTER COLUMN expression TYPE JSONB
        USING CASE WHEN expression ~ '^\s*\{' THEN expression::jsonb ELSE '{}'::jsonb END;
    ALTER TABLE semantic.meta_metric ALTER COLUMN expression SET DEFAULT '{}'::jsonb;
  END IF;
END $$;
COMMENT ON COLUMN semantic.meta_metric.expression IS
  '结构化度量定义 {field, aggregator, additive}，非 SQL 文本（aggregator ∈ SUM/COUNT/COUNT_DISTINCT/AVG/MAX/MIN）';

ALTER TABLE IF EXISTS semantic.meta_metric
  ADD COLUMN IF NOT EXISTS biz_name TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS table_name TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS family_id TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS discriminator TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS confusable_with TEXT[] NOT NULL DEFAULT '{}',
  ADD COLUMN IF NOT EXISTS examples TEXT[] NOT NULL DEFAULT '{}',
  ADD COLUMN IF NOT EXISTS formula JSONB,
  ADD COLUMN IF NOT EXISTS source_type TEXT NOT NULL DEFAULT 't1'
      CHECK (source_type IN ('t1', 'realtime')),
  ADD COLUMN IF NOT EXISTS is_additive BOOLEAN NOT NULL DEFAULT TRUE,
  ADD COLUMN IF NOT EXISTS unit TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS output_format TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS effective_from DATE,
  ADD COLUMN IF NOT EXISTS semantic_binding TEXT NOT NULL DEFAULT '';
COMMENT ON COLUMN semantic.meta_metric.biz_name IS '展示用业务名（name 为唯一英文标识）';
COMMENT ON COLUMN semantic.meta_metric.table_name IS '度量来源物理表名（一期单表度量）';
COMMENT ON COLUMN semantic.meta_metric.family_id IS '指标族：同业务概念的多口径归一族，召回先收族';
COMMENT ON COLUMN semantic.meta_metric.discriminator IS '判别字段/判别说明：生成澄清问句的依据';
COMMENT ON COLUMN semantic.meta_metric.confusable_with IS '易混指标名清单，强制登记';
COMMENT ON COLUMN semantic.meta_metric.examples IS '示例问法（>=3 条）';
COMMENT ON COLUMN semantic.meta_metric.formula IS '派生指标公式树（ADD/SUBTRACT/MULTIPLY/DIVIDE），基础度量为 NULL';
COMMENT ON COLUMN semantic.meta_metric.source_type IS '服务类型：t1=离线预聚合（一期）/ realtime=实时（预留）';
COMMENT ON COLUMN semantic.meta_metric.is_additive IS '可加性：不可加度量禁止跨组聚合';
COMMENT ON COLUMN semantic.meta_metric.unit IS '度量单位（元/人/件/%）';
COMMENT ON COLUMN semantic.meta_metric.output_format IS '表达格式：percent 等';
COMMENT ON COLUMN semantic.meta_metric.effective_from IS '口径生效日（空=长期有效）';
COMMENT ON COLUMN semantic.meta_metric.semantic_binding IS '指标定义稳定版本哈希，进契约/指纹/快照';

-- ------------------------------------------------------------
-- 12. 行列权限策略（docs/语义层设计.md §4；迁移 0008 + 0012 + 0014 同步）
-- 登记在语义层，执行在指标查询编译期（fail-closed）
-- 0012：权限值按「主体×维度」抽成 role_scope 一份、多表共用；
--       meta_row_policy 退化为「表×维度」声明（物理字段 + 是否必须注入）
-- 0014：业务角色独立成 biz_role / biz_user_role，与 platform 系统角色分治；
--       role_scope.subject_type='role' 时 subject_id 存 biz_role.id
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS semantic.biz_role (
  id            BIGSERIAL PRIMARY KEY,
  datasource_id BIGINT      NOT NULL REFERENCES semantic.meta_datasource(id) ON DELETE CASCADE,
  role_code     TEXT        NOT NULL,
  role_name     TEXT        NOT NULL,
  schema_name   TEXT        NOT NULL DEFAULT '',
  description   TEXT        NOT NULL DEFAULT '',
  enabled       BOOLEAN     NOT NULL DEFAULT TRUE,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (datasource_id, role_code)
);
COMMENT ON TABLE semantic.biz_role IS '业务角色：按数据源隔离，行/列权限的主体来源';
COMMENT ON COLUMN semantic.biz_role.role_code IS '角色编码，同一数据源内唯一';
COMMENT ON COLUMN semantic.biz_role.schema_name IS '归属模式；空串表示不限模式（存量兼容），用于权限配置页按模式过滤';

CREATE TABLE IF NOT EXISTS semantic.biz_user_role (
  id            BIGSERIAL PRIMARY KEY,
  biz_role_id   BIGINT      NOT NULL REFERENCES semantic.biz_role(id) ON DELETE CASCADE,
  user_id       VARCHAR(32) NOT NULL,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (biz_role_id, user_id)
);
COMMENT ON TABLE semantic.biz_user_role IS '用户↔业务角色绑定（user_id 为 platform.user.id 逻辑引用）';
CREATE INDEX IF NOT EXISTS idx_biz_user_role_user
  ON semantic.biz_user_role (user_id);

CREATE TABLE IF NOT EXISTS semantic.role_scope (
  id            BIGSERIAL PRIMARY KEY,
  subject_type  TEXT        NOT NULL DEFAULT 'role'
                CHECK (subject_type IN ('role', 'user', 'all')),
  subject_id    TEXT        NOT NULL DEFAULT '',
  datasource_id BIGINT      NOT NULL DEFAULT 0,
  scope_dim     TEXT        NOT NULL,
  scope_type    TEXT        NOT NULL DEFAULT 'dept'
                CHECK (scope_type IN ('dept', 'self', 'custom')),
  scope_values  JSONB       NOT NULL DEFAULT '[]'::jsonb,
  enabled       BOOLEAN     NOT NULL DEFAULT TRUE,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (subject_type, subject_id, scope_dim)
);
COMMENT ON TABLE semantic.role_scope IS '角色/用户数据范围：主体×维度→值集合，多表共用';
COMMENT ON COLUMN semantic.role_scope.subject_id IS '主体标识：role=biz_role.id；user=platform.user.id；all 时为空';
COMMENT ON COLUMN semantic.role_scope.datasource_id IS '归属数据集 meta_datasource.id；0=全局（存量兼容），非 0 仅该数据集生效';
COMMENT ON COLUMN semantic.role_scope.scope_dim IS '权限维度逻辑名（如 branch_id），meta_row_policy 按此引用；同维度值只存一份';
COMMENT ON COLUMN semantic.role_scope.scope_values IS '白名单值数组（dept）；self 时为空，运行期取 user_id';
CREATE INDEX IF NOT EXISTS idx_role_scope_subject
  ON semantic.role_scope (subject_type, subject_id);
CREATE INDEX IF NOT EXISTS idx_role_scope_datasource
  ON semantic.role_scope (datasource_id, scope_dim);

CREATE TABLE IF NOT EXISTS semantic.meta_row_policy (
  id            BIGSERIAL PRIMARY KEY,
  datasource_id BIGINT      NOT NULL REFERENCES semantic.meta_datasource(id) ON DELETE CASCADE,
  schema_name   TEXT        NOT NULL DEFAULT '',
  table_name    TEXT        NOT NULL,
  scope_dim     TEXT        NOT NULL,
  scope_field   TEXT        NOT NULL,
  scope_type    TEXT        NOT NULL DEFAULT 'dept'
                CHECK (scope_type IN ('dept', 'self', 'custom')),
  required      BOOLEAN     NOT NULL DEFAULT TRUE,
  enabled       BOOLEAN     NOT NULL DEFAULT TRUE,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (datasource_id, schema_name, table_name, scope_dim)
);
COMMENT ON TABLE semantic.meta_row_policy IS '行权限策略：表×维度声明（物理字段+是否必须注入）';
COMMENT ON COLUMN semantic.meta_row_policy.scope_dim IS '权限维度逻辑名，关联 role_scope.scope_dim';
COMMENT ON COLUMN semantic.meta_row_policy.scope_field IS '本表物理冗余字段（如 sales_branch_id），注册期强校验';
COMMENT ON COLUMN semantic.meta_row_policy.required IS 'true=该表必须有行权限节点，无范围命中即 fail-closed';
CREATE INDEX IF NOT EXISTS idx_meta_row_policy_tbl
  ON semantic.meta_row_policy (datasource_id, schema_name, table_name);

-- 0015：列权限策略改用 column_id 外键（与 meta_column 同一套坐标），
--       datasource_id/schema/table/column 名称由 join 得到，不再物理冗余
CREATE TABLE IF NOT EXISTS semantic.meta_column_policy (
  id            BIGSERIAL PRIMARY KEY,
  column_id     BIGINT      NOT NULL REFERENCES semantic.meta_column(id) ON DELETE CASCADE,
  policy_type   TEXT        NOT NULL
                CHECK (policy_type IN ('hidden', 'masked')),
  mask_rule     TEXT        NOT NULL DEFAULT ''
                CHECK (mask_rule IN ('', 'hash', 'truncate', 'null')),
  subject_type  TEXT        NOT NULL DEFAULT 'role'
                CHECK (subject_type IN ('role', 'user', 'all')),
  subject_id    TEXT        NOT NULL DEFAULT '',
  enabled       BOOLEAN     NOT NULL DEFAULT TRUE,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (column_id, subject_type, subject_id)
);
COMMENT ON TABLE semantic.meta_column_policy IS '列权限策略：hidden 不进 Scan 与模型上下文；masked 按规则脱敏后返回';
COMMENT ON COLUMN semantic.meta_column_policy.column_id IS '目标列 meta_column.id（唯一坐标，消除字符串四元组）';
COMMENT ON COLUMN semantic.meta_column_policy.subject_id IS '主体标识：role=biz_role.id；user=platform.user.id；all 时为空';
COMMENT ON COLUMN semantic.meta_column_policy.mask_rule IS '脱敏规则：hash / truncate / null';
CREATE INDEX IF NOT EXISTS idx_meta_column_policy_col
  ON semantic.meta_column_policy (column_id);

