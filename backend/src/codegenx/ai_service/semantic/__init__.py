"""语义层公共 API。

跨域调用方（工具 / 管理端路由 / 指标查询编译）只从这里导入，禁止直接 import repository。
子包：catalog（表信息管理端）、metrics（指标卡管理端）、policy（角色数据范围与行权限策略管理端）、
collection（采集）、retrieval（召回与上下文组装）、snapshot（编译期只读快照）。
"""

from codegenx.ai_service.semantic.catalog import catalog_service
from codegenx.ai_service.semantic.metrics import metric_service
from codegenx.ai_service.semantic.policy import biz_role_service, policy_service
from codegenx.ai_service.semantic.retrieval import retrieval_service
from codegenx.ai_service.semantic.retrieval.disambiguate import disambiguate
from codegenx.ai_service.semantic.retrieval.retrieval_service import (
    build_context,
    find_join_path,
    get_columns,
    get_table_cards,
    list_datasources,
    resolve_datasource,
    search_metrics,
    search_tables,
    search_verified_queries,
)
from codegenx.ai_service.semantic.semantic_meta import (
    ColumnCard,
    MetricCard,
    RelationEdge,
    SemanticMeta,
)
from codegenx.ai_service.semantic.snapshot import snapshot_service
from codegenx.ai_service.semantic.snapshot.snapshot_service import load_meta

__all__ = [
    "catalog_service",
    "metric_service",
    "policy_service",
    "biz_role_service",
    "retrieval_service",
    "snapshot_service",
    # 召回常用扁平用例（retrieval_service）
    "list_datasources",
    "resolve_datasource",
    "get_table_cards",
    "get_columns",
    "find_join_path",
    "search_tables",
    "search_metrics",
    "search_verified_queries",
    "build_context",
    # B1 消歧（disambiguate 子包）
    "disambiguate",
    # 编译期快照（snapshot_service）
    "load_meta",
    # 编译期 DTO
    "SemanticMeta",
    "MetricCard",
    "ColumnCard",
    "RelationEdge",
]
