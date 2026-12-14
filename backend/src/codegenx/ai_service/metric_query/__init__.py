"""指标查询公共 API：逻辑意图 → 编译契约 → 安全执行。

跨域调用方（契约问数工具）只从这里导入 compile_contract / execute_contract，
不直接 import compiler / gates / snapshot。子模块：contract（编译）、snapshot（持久化）、
executor（执行）、permission（行权限）、verify（验算）。
"""

from codegenx.ai_service.metric_query.constants import (
    CLARIFIABLE_CODES,
    FALLBACK_CODES,
    ErrorCode,
    QAError,
)
from codegenx.ai_service.metric_query.query_service import (
    CompileResult,
    ExecuteResult,
    compile_contract,
    execute_contract,
)

__all__ = [
    "compile_contract",
    "execute_contract",
    "CompileResult",
    "ExecuteResult",
    "ErrorCode",
    "QAError",
    "CLARIFIABLE_CODES",
    "FALLBACK_CODES",
]
