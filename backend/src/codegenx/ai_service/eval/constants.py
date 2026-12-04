"""评测域常量：run 状态机 + 上下文阈值。

被 runner / service / 测试共同引用，不依赖任何子包。
"""


# run 状态机：pending → queued → running → completed/failed；取消为协作式
RUN_STATUS_PENDING = "pending"
RUN_STATUS_QUEUED = "queued"
RUN_STATUS_RUNNING = "running"
RUN_STATUS_COMPLETED = "completed"
RUN_STATUS_FAILED = "failed"
RUN_STATUS_CANCELLED = "cancelled"

# run_item 状态
ITEM_PENDING = "pending"
ITEM_RUNNING = "running"
ITEM_DONE = "done"
ITEM_FAILED = "failed"

# 上下文占用超过该比例视为"需要压缩"（与 trace 侧 breach 阈值 0.8 对齐）
CONTEXT_BREACH_RATIO = 0.8

# 人工允许的标注项
REVIEW_NAMES = ("analysis", "answer", "misjudge")
