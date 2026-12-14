"""契约执行子包：安全执行与结果指纹。"""

# 显式导入子模块：使 executor.runner 属性引用（query_service 执行链路）可靠可用，
# 不依赖调用方恰好 import 过 runner 子模块
from codegenx.ai_service.metric_query.executor.runner import (  # noqa: F401
    result_fingerprint,
    run_contract_sql,
)

