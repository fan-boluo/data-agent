"""semantic schema ORM 声明：语义层资产与策略（PG 元数据库，供业务代码共享）。

表结构真源：init/semantic_schema.sql + migrations/versions/0008_semantic_metric_cards.py。
约定：
  1. 本文件是 semantic 域表结构的唯一 ORM 声明入口，业务子包不得重复声明；
  2. embedding 列用自定义 Vector 类型映射（不引入 pgvector Python 依赖）；
     向量检索 SQL 走 postgres_client 裸 SQL；
  3. query_contract / query_snapshot 属指标查询域，声明在 tables/metric_query.py
     （表同在该 schema，本期不迁 schema）；
  4. 表未纳入 alembic target_metadata（vector 列比较需额外 comparator，收益不抵成本），
     迁移继续手写；"模型-库一致"由 tests/db/test_semantic_models.py 兜底。
"""

from datetime import date, datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from shared.models.orm_utils import jsonb_default, now_default, tstz_column


class Vector(sa.types.UserDefinedType):
    """pgvector 的 vector 列类型（仅做类型映射，读写按文本字面量）。"""

    cache_ok = True

    def __init__(self, dim: int = 512) -> None:
        self.dim = dim

    def get_col_spec(self, **kw: Any) -> str:
        return f"vector({self.dim})"

    def bind_expression(self, bindvalue: Any) -> Any:
        # 绑定值经 bind_processor 已是文本 '[...]'，显式 CAST 为 vector，避免 asyncpg 文本/向量类型不匹配
        return sa.cast(bindvalue, self)

    def bind_processor(self, dialect):  # noqa: ANN001
        """写入：list[float] → '[1,2,3]'（pgvector 文本格式）。"""

        def process(value: Any) -> str | None:
            if value is None or isinstance(value, str):
                return value
            return "[" + ",".join(str(float(v)) for v in value) + "]"

        return process

    def result_processor(self, dialect, coltype):  # noqa: ANN001, ARG002
        """读取：'[1,2,3]' → list[float]。"""

        def process(value: Any) -> list[float] | None:
            if value is None or isinstance(value, list):
                return value
            text = str(value).strip().strip("[]")
            return [float(x) for x in text.split(",")] if text else []

        return process


class SemanticBase(DeclarativeBase):
    """semantic schema ORM 基类。"""

    metadata = sa.MetaData(schema="semantic")


metadata = SemanticBase.metadata


# ------------------------------------------------------------
# 数据源与主题域
# ------------------------------------------------------------
class MetaDatasource(SemanticBase):
    __tablename__ = "meta_datasource"
    __table_args__ = {"comment": "数据源登记锚点（身份真源在 dataset_catalog 目录；name 是工具参数 datasource 的取值）"}

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(
        sa.Text, nullable=False, unique=True, comment="数据源名（工具参数取值，= 目录 db 名）"
    )
    enabled: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default=sa.text("true"), comment="是否启用（运行态开关，检索链路过滤）"
    )
    created_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())
    updated_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())


class MetaSchema(SemanticBase):
    __tablename__ = "meta_schema"
    __table_args__ = (
        sa.UniqueConstraint("datasource_id", "name", name="meta_schema_datasource_id_name_key"),
        {"comment": "实际采集到的库内 schema（派生数据，身份清单以 dataset_catalog 目录为准）"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True)
    datasource_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("semantic.meta_datasource.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(sa.Text, nullable=False, comment="schema 名")
    domain: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="主题域（销售/会员/库存）")
    created_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())
    updated_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())


# ------------------------------------------------------------
# 表卡 / 列卡
# ------------------------------------------------------------
class MetaTable(SemanticBase):
    __tablename__ = "meta_table"
    __table_args__ = (
        sa.UniqueConstraint("schema_id", "name", name="meta_table_schema_id_name_key"),
        sa.CheckConstraint("status IN ('draft', 'verified', 'deprecated')", name="meta_table_status_check"),
        {"comment": "表卡：业务含义/粒度/主键/主题域标签，召回单元"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True)
    schema_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("semantic.meta_schema.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(sa.Text, nullable=False, comment="表名")
    comment: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="库内原始注释")
    business_desc: Mapped[str] = mapped_column(
        sa.Text, nullable=False, server_default="", comment="业务含义（人工维护）"
    )
    grain: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="粒度：一行代表什么")
    primary_key: Mapped[list[str]] = mapped_column(ARRAY(sa.Text), nullable=False, server_default=sa.text("'{}'"))
    row_estimate: Mapped[int] = mapped_column(sa.BigInteger, nullable=False, server_default="0", comment="行数估算")
    tags: Mapped[list[str]] = mapped_column(ARRAY(sa.Text), nullable=False, server_default=sa.text("'{}'"))
    owner: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="负责人")
    status: Mapped[str] = mapped_column(
        sa.Text, nullable=False, server_default="draft", comment="draft/verified/deprecated"
    )
    source_hash: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="结构指纹，增量采集用")
    embedding: Mapped[list[float] | None] = mapped_column(Vector(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())
    updated_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())


class MetaColumn(SemanticBase):
    __tablename__ = "meta_column"
    __table_args__ = (
        sa.UniqueConstraint("table_id", "name", name="meta_column_table_id_name_key"),
        sa.CheckConstraint("role IN ('dimension', 'measure', 'time', 'key', 'unknown')", name="meta_column_role_check"),
        {"comment": "列卡：业务含义/同义词/枚举值/是否敏感字段/列角色"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True)
    table_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("semantic.meta_table.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(sa.Text, nullable=False, comment="列名")
    ordinal: Mapped[int] = mapped_column(sa.Integer, nullable=False, server_default="0", comment="列序")
    data_type: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="数据类型")
    nullable: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, server_default=sa.text("true"))
    comment: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="库内原始注释")
    business_desc: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="业务含义")
    synonyms: Mapped[list[str]] = mapped_column(ARRAY(sa.Text), nullable=False, server_default=sa.text("'{}'"))
    is_pii: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default=sa.text("false"), comment="敏感字段"
    )
    cardinality: Mapped[int] = mapped_column(sa.BigInteger, nullable=False, server_default="0", comment="基数估算")
    sample_values: Mapped[Any | None] = mapped_column(JSONB, nullable=True, comment="样本值/枚举")
    embedding: Mapped[list[float] | None] = mapped_column(Vector(512), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())
    role: Mapped[str] = mapped_column(
        sa.Text, nullable=False, server_default="unknown", comment="dimension/measure/time/key/unknown"
    )
    default_agg: Mapped[str | None] = mapped_column(sa.Text, nullable=True, comment="度量列默认聚合")
    value_domain: Mapped[Any | None] = mapped_column(JSONB, nullable=True, comment="值域/枚举同义词")


# ------------------------------------------------------------
# 关系边
# ------------------------------------------------------------
class MetaRelation(SemanticBase):
    __tablename__ = "meta_relation"
    __table_args__ = (
        sa.CheckConstraint("rel_type IN ('fk', 'declared', 'inferred', 'mined')", name="meta_relation_rel_type_check"),
        {"comment": "表间关系边：fk/declared/inferred/mined"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True)
    datasource_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("semantic.meta_datasource.id", ondelete="CASCADE"), nullable=False
    )
    from_table_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("semantic.meta_table.id", ondelete="CASCADE"), nullable=False
    )
    to_table_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("semantic.meta_table.id", ondelete="CASCADE"), nullable=False
    )
    from_columns: Mapped[list[str]] = mapped_column(ARRAY(sa.Text), nullable=False, server_default=sa.text("'{}'"))
    to_columns: Mapped[list[str]] = mapped_column(ARRAY(sa.Text), nullable=False, server_default=sa.text("'{}'"))
    rel_type: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="inferred", comment="关系类型")
    confidence: Mapped[float] = mapped_column(sa.REAL, nullable=False, server_default="0.5", comment="0~1 置信度")
    provenance: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="来源")
    verified: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, server_default=sa.text("false"))
    created_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())
    updated_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())


# ------------------------------------------------------------
# 指标卡（业务口径，指标即代码）
# ------------------------------------------------------------
class MetaMetric(SemanticBase):
    __tablename__ = "meta_metric"
    __table_args__ = (
        sa.UniqueConstraint("datasource_id", "name", name="meta_metric_datasource_id_name_key"),
        sa.CheckConstraint("status IN ('draft', 'verified', 'deprecated')", name="meta_metric_status_check"),
        sa.CheckConstraint("source_type IN ('t1', 'realtime')", name="meta_metric_source_type_check"),
        {"comment": "指标卡：口径定义 + 结构化度量 + 可下钻维度"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True)
    datasource_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("semantic.meta_datasource.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(sa.Text, nullable=False, comment="唯一英文标识")
    biz_name: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="展示业务名")
    synonyms: Mapped[list[str]] = mapped_column(ARRAY(sa.Text), nullable=False, server_default=sa.text("'{}'"))
    definition: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="业务口径描述")
    # 结构化度量 {field, aggregator, additive}，非 SQL 文本（语义层设计.md §3）
    expression: Mapped[Any] = mapped_column(
        JSONB, nullable=False, server_default=jsonb_default("{}"), comment="结构化度量定义"
    )
    default_filters: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="固定过滤")
    grain: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="行粒度")
    dimensions: Mapped[list[str]] = mapped_column(
        ARRAY(sa.Text), nullable=False, server_default=sa.text("'{}'"), comment="维度白名单"
    )
    owner: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="")
    version: Mapped[int] = mapped_column(sa.Integer, nullable=False, server_default="1", comment="口径版本")
    status: Mapped[str] = mapped_column(
        sa.Text, nullable=False, server_default="draft", comment="draft/verified/deprecated"
    )
    embedding: Mapped[list[float] | None] = mapped_column(Vector(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())
    updated_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())
    default_time_field: Mapped[str] = mapped_column(
        sa.Text, nullable=False, server_default="", comment="默认时间字段（逻辑列名）"
    )
    schema_name: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="归属 schema")
    table_name: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="度量来源物理表")
    family_id: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="指标族")
    discriminator: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="判别字段/说明")
    confusable_with: Mapped[list[str]] = mapped_column(ARRAY(sa.Text), nullable=False, server_default=sa.text("'{}'"))
    examples: Mapped[list[str]] = mapped_column(ARRAY(sa.Text), nullable=False, server_default=sa.text("'{}'"))
    formula: Mapped[Any | None] = mapped_column(JSONB, nullable=True, comment="派生指标公式树")
    source_type: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="t1", comment="t1/realtime")
    is_additive: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default=sa.text("true"), comment="可加性"
    )
    unit: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="单位")
    output_format: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="percent 等")
    effective_from: Mapped[date | None] = mapped_column(sa.Date, nullable=True, comment="口径生效日")
    semantic_binding: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="定义版本哈希")


# ------------------------------------------------------------
# 已验证问答（few-shot）
# ------------------------------------------------------------
class MetaVerifiedQuery(SemanticBase):
    __tablename__ = "meta_verified_query"
    __table_args__ = {"comment": "已验证问答对，人工确认后入库"}

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True)
    datasource_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("semantic.meta_datasource.id", ondelete="CASCADE"), nullable=False
    )
    question: Mapped[str] = mapped_column(sa.Text, nullable=False, comment="自然语言问题")
    sql: Mapped[str] = mapped_column(sa.Text, nullable=False, comment="确定性 SQL")
    result_summary: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="结果摘要")
    verified_by: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="确认人")
    embedding: Mapped[list[float] | None] = mapped_column(Vector(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())


# ------------------------------------------------------------
# 业务角色（0014）：与 platform 系统角色分治
# 数据权限主体来自 BizRole，平台身份与功能权限仍归 platform.role / user_role
# ------------------------------------------------------------
class BizRole(SemanticBase):
    __tablename__ = "biz_role"
    __table_args__ = (
        sa.UniqueConstraint("datasource_id", "role_code", name="biz_role_ds_code_key"),
        {"comment": "业务角色：按数据源隔离，行/列权限的主体来源"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True)
    datasource_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("semantic.meta_datasource.id", ondelete="CASCADE"), nullable=False
    )
    role_code: Mapped[str] = mapped_column(sa.Text, nullable=False, comment="角色编码，同一数据源内唯一")
    role_name: Mapped[str] = mapped_column(sa.Text, nullable=False)
    schema_name: Mapped[str] = mapped_column(
        sa.Text,
        nullable=False,
        server_default="",
        comment="归属模式；空串表示不限（存量兼容），用于权限配置页按模式过滤",
    )
    description: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="")
    enabled: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, server_default=sa.text("true"))
    created_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())
    updated_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())


class BizUserRole(SemanticBase):
    __tablename__ = "biz_user_role"
    __table_args__ = (
        sa.UniqueConstraint("biz_role_id", "user_id", name="biz_user_role_role_user_key"),
        {"comment": "用户↔业务角色绑定（user_id 为 platform.user.id 逻辑引用）"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True)
    biz_role_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("semantic.biz_role.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(sa.String(32), nullable=False, comment="platform.user.id")
    created_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())
    updated_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())


# ------------------------------------------------------------
# 行/列权限策略（编译期强制，登记在语义层）
# 0012：主体绑定抽到 RoleScope，MetaRowPolicy 退化为表×维度声明
# 0014：role 主体的 subject_id 改存 BizRole.id（文本）
# ------------------------------------------------------------
class RoleScope(SemanticBase):
    __tablename__ = "role_scope"
    __table_args__ = (
        sa.CheckConstraint("subject_type IN ('role', 'user', 'all')", name="role_scope_subject_type_check"),
        sa.CheckConstraint("scope_type IN ('dept', 'self', 'custom')", name="role_scope_scope_type_check"),
        sa.UniqueConstraint(
            "subject_type",
            "subject_id",
            "scope_dim",
            name="role_scope_subject_dim_key",
        ),
        {"comment": "角色/用户数据范围：主体×维度→值集合，多表共用"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True)
    subject_type: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="role", comment="role/user/all")
    subject_id: Mapped[str] = mapped_column(
        sa.Text,
        nullable=False,
        server_default="",
        comment="主体标识：role=biz_role.id；user=platform.user.id；all 时为空",
    )
    datasource_id: Mapped[int] = mapped_column(
        sa.BigInteger,
        nullable=False,
        server_default=sa.text("0"),
        comment="归属数据集；0=全局（存量兼容），非 0 仅该数据集生效",
    )
    scope_dim: Mapped[str] = mapped_column(sa.Text, nullable=False, comment="权限维度逻辑名（如 branch_id）")
    scope_type: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="dept", comment="dept/self/custom")
    scope_values: Mapped[Any] = mapped_column(
        JSONB, nullable=False, server_default=jsonb_default("[]"), comment="白名单值数组；self 时为空"
    )
    enabled: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, server_default=sa.text("true"))
    created_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())
    updated_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())


class MetaRowPolicy(SemanticBase):
    __tablename__ = "meta_row_policy"
    __table_args__ = (
        sa.CheckConstraint("scope_type IN ('dept', 'self', 'custom')", name="meta_row_policy_scope_type_check"),
        sa.UniqueConstraint(
            "datasource_id",
            "schema_name",
            "table_name",
            "scope_dim",
            name="meta_row_policy_ds_schema_table_dim_key",
        ),
        {"comment": "行权限策略：表×维度声明（物理字段+是否必须注入）"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True)
    datasource_id: Mapped[int] = mapped_column(
        sa.BigInteger, sa.ForeignKey("semantic.meta_datasource.id", ondelete="CASCADE"), nullable=False
    )
    schema_name: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="")
    table_name: Mapped[str] = mapped_column(sa.Text, nullable=False)
    scope_dim: Mapped[str] = mapped_column(sa.Text, nullable=False, comment="权限维度逻辑名，关联 role_scope.scope_dim")
    scope_field: Mapped[str] = mapped_column(sa.Text, nullable=False, comment="本表物理冗余字段（如 sales_branch_id）")
    scope_type: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="dept", comment="dept/self/custom")
    required: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default=sa.text("true"), comment="true=必须注入行权限节点（fail-closed）"
    )
    enabled: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, server_default=sa.text("true"))
    created_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())
    updated_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())


class MetaColumnPolicy(SemanticBase):
    __tablename__ = "meta_column_policy"
    __table_args__ = (
        sa.CheckConstraint("policy_type IN ('hidden', 'masked')", name="meta_column_policy_policy_type_check"),
        sa.CheckConstraint("mask_rule IN ('', 'hash', 'truncate', 'null')", name="meta_column_policy_mask_rule_check"),
        sa.CheckConstraint("subject_type IN ('role', 'user', 'all')", name="meta_column_policy_subject_type_check"),
        sa.UniqueConstraint(
            "column_id",
            "subject_type",
            "subject_id",
            name="meta_column_policy_col_subject_key",
        ),
        {"comment": "列权限策略：hidden 不出现；masked 按规则脱敏"},
    )

    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True)
    column_id: Mapped[int] = mapped_column(
        sa.BigInteger,
        sa.ForeignKey("semantic.meta_column.id", ondelete="CASCADE"),
        nullable=False,
        comment="目标列 meta_column.id（唯一坐标）",
    )
    policy_type: Mapped[str] = mapped_column(sa.Text, nullable=False, comment="hidden/masked")
    mask_rule: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="", comment="hash/truncate/null")
    subject_type: Mapped[str] = mapped_column(sa.Text, nullable=False, server_default="role", comment="role/user/all")
    subject_id: Mapped[str] = mapped_column(
        sa.Text,
        nullable=False,
        server_default="",
        comment="主体标识：role=biz_role.id；user=platform.user.id；all 时为空",
    )
    enabled: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, server_default=sa.text("true"))
    created_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())
    updated_at: Mapped[datetime] = mapped_column(tstz_column(), nullable=False, server_default=now_default())
