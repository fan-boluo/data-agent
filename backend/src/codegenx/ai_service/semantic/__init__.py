"""语义层公共 API。

跨域调用方（工具 / 管理端路由 / 指标查询编译）只从这里导入 service 模块，禁止直接 import repository。
按表拆分的子包：datasource（含 schema）、table、column、relation、metrics、policy、
collection（采集）、retrieval（召回与上下文组装）、readiness（数据就绪）。

编译期门禁不再走全量快照，而是通过 metric_query.lookup.SemanticLookup
按名称/用途定向访问各表 service；本包只导出编译期 DTO，不导出快照容器。
"""

from codegenx.ai_service.semantic.column import column_service
from codegenx.ai_service.semantic.datasource import datasource_service
from codegenx.ai_service.semantic.metrics import metric_service
from codegenx.ai_service.semantic.policy import biz_role_service, policy_service
from codegenx.ai_service.semantic.relation import relation_service
from codegenx.ai_service.semantic.retrieval import retrieval_service
from codegenx.ai_service.semantic.retrieval.disambiguate import MetricDisambiguator, resolve_metrics
from codegenx.ai_service.semantic.retrieval.retrieval_service import (
    build_context,
    find_join_path,
    search_metrics,
    search_tables,
    search_verified_queries,
)
from codegenx.ai_service.semantic.semantic_meta import (
    ColumnCard,
    MetricCard,
    QueryWhitelist,
    RelationEdge,
)
from codegenx.ai_service.semantic.table import table_service

__all__ = [
    # 按表拆分的 service 子包
    "datasource_service",
    "table_service",
    "column_service",
    "relation_service",
    "metric_service",
    "policy_service",
    "biz_role_service",
    "retrieval_service",
    # 召回常用扁平用例（retrieval_service）；数据源解析归 datasource_service，
    # 表精读/JOIN 编排（describe_table / find_join_path）经本包或 retrieval_service 调用
    "find_join_path",
    "search_tables",
    "search_metrics",
    "search_verified_queries",
    "build_context",
    # B1 消歧（disambiguate 子包：唯一入口 resolve_metrics + 可注入澄清器的用例类）
    "resolve_metrics",
    "MetricDisambiguator",
    # 编译期 DTO（形状定义，非快照容器）
    "MetricCard",
    "ColumnCard",
    "RelationEdge",
    "QueryWhitelist",
]
