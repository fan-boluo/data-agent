"""意图子包：查询意图模型 + 追问槽位继承/基线复用判定。

intent.py 是模型输出（逻辑名白名单 + 注入扫描 + G1 完整性校验的唯一实现）；
followup.py 是 B7 追问的纯函数操作（merge_intent / check_baseline_reusable /
is_partial_intent），主链路未接线，且不依赖契约持久化层。
"""

from codegenx.ai_service.metric_query.intention.followup import (
    FollowupBaseline,
    FollowupMerge,
    check_baseline_reusable,
    is_partial_intent,
    merge_intent,
)
from codegenx.ai_service.metric_query.intention.intent import (
    FilterSpec,
    HavingSpec,
    OrderSpec,
    QueryIntent,
    TimeSpec,
)

__all__ = [
    "QueryIntent",
    "TimeSpec",
    "FilterSpec",
    "OrderSpec",
    "HavingSpec",
    "FollowupBaseline",
    "FollowupMerge",
    "merge_intent",
    "check_baseline_reusable",
    "is_partial_intent",
]
