"""指标查询公共 API：逻辑意图 → 解析门禁 → 契约编译 → 受控执行 → 结果验算。

跨域调用方只从这里导入用例与意图模型，不直接 import 子包内部模块：
  - run_query_metric：问数一步用例（编译 + 执行）；
  - compile_query / execute_query：分步用例；
  - verify_evidence：报告证据绑定（按契约重执行 + claim 平台复算）；
  - load_latest_compiled：会话最近一条已编译契约（路由层基线信号）。
子包：intention（意图）、gate（解析门禁 + 审计三道闸）、contract（契约编译）、
execute（执行）、verify（验算）、snapshot（契约持久化）；lookup 为唯一取数口。
"""

from codegenx.ai_service.metric_query.compile_service import compile_query
from codegenx.ai_service.metric_query.constants import (
    CLARIFIABLE_CODES,
    FALLBACK_CODES,
    ErrorCode,
    QAError,
)
from codegenx.ai_service.metric_query.execute.evidence_service import verify_evidence
from codegenx.ai_service.metric_query.execute.execute_service import execute_query
from codegenx.ai_service.metric_query.intention.intent import QueryIntent
from codegenx.ai_service.metric_query.query_dto import CompileResult, ExecuteResult, QueryMetricOutcome
from codegenx.ai_service.metric_query.query_service import run_query_metric
from codegenx.ai_service.metric_query.snapshot.contract_service import load_latest_compiled

__all__ = [
    "run_query_metric",
    "compile_query",
    "execute_query",
    "verify_evidence",
    "load_latest_compiled",
    "QueryMetricOutcome",
    "CompileResult",
    "ExecuteResult",
    "QueryIntent",
    "ErrorCode",
    "QAError",
    "CLARIFIABLE_CODES",
    "FALLBACK_CODES",
]
