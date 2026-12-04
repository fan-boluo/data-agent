"""Contract-first 问数层：intent → 门禁 → 确定性 SQL → 契约执行。

对外主要符号：
  - 错误：ErrorCode / QAError
  - 意图：QueryIntent / TimeSpec / FilterSpec / OrderSpec
  - 时间：parse_time / previous_period
  - 门禁：GateContext / GateReport / ResolvedQuery / run_gates
  - 编译：compile_query
  - 存储：resolve_datasource / load_meta / save_contract / load_contract /
          load_recent_contract / save_snapshot
"""

from codegenx.ai_service.semantic.contract.compiler import compile_query
from codegenx.ai_service.semantic.contract.errors import CLARIFIABLE_CODES, ErrorCode, QAError
from codegenx.ai_service.semantic.contract.gates import (
    ColumnRef,
    GateContext,
    GateReport,
    JoinStep,
    ResolvedQuery,
    run_gates,
)
from codegenx.ai_service.semantic.contract.intent import (
    FilterSpec,
    OrderSpec,
    QueryIntent,
    TimeSpec,
)
from codegenx.ai_service.semantic.contract.store import (
    ColumnCard,
    MetricCard,
    RelationEdge,
    SemanticMeta,
    load_contract,
    load_meta,
    load_recent_contract,
    resolve_datasource,
    save_contract,
    save_snapshot,
)
from codegenx.ai_service.semantic.contract.time_parser import parse_time, previous_period

__all__ = [
    "ErrorCode",
    "QAError",
    "CLARIFIABLE_CODES",
    "QueryIntent",
    "TimeSpec",
    "FilterSpec",
    "OrderSpec",
    "parse_time",
    "previous_period",
    "GateContext",
    "GateReport",
    "ResolvedQuery",
    "ColumnRef",
    "JoinStep",
    "run_gates",
    "compile_query",
    "MetricCard",
    "ColumnCard",
    "RelationEdge",
    "SemanticMeta",
    "resolve_datasource",
    "load_meta",
    "save_contract",
    "load_contract",
    "load_recent_contract",
    "save_snapshot",
]
