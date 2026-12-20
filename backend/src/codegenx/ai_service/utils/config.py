import json
from functools import lru_cache
from pathlib import Path
from typing import ClassVar

from pydantic import AliasChoices, BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel
from pydantic_settings import BaseSettings

_CONFIG_PATH = Path(__file__).resolve().parents[4] / "config.json"  # ai_service/utils/config.py → 上跳 4 级为 backend/


class Base(BaseModel):
    """Base model that accepts both camelCase and snake_case keys.
    可包含除了configmodel里面明确的其它字段
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class AgentMemoryPolicy(Base):
    """智能体记忆读写策略（P4 §10.5，hot/warm 仍按 app+user 全局共享，起步不分片）。"""

    read_types: list[str] | None = None  # 注入时允许的记忆类型过滤；None=全部
    write_enabled: bool = True  # 是否参与记忆提炼（纯执行类智能体可关写，防污染）
    write_types: list[str] | None = None  # 允许提炼成的记忆类型；None=不限


def split_model_chain(model_name: str | None, default: str = "") -> list[str]:
    """逗号分隔模型链 → 模型列表（剔除空项；空配置回落 default）。

    组件（agent / compact / summary / memory）统一用本函数解析 model_name，
    避免「整串逗号名被当成单个模型名」导致预热与调用全部落空。
    """
    raw = str(model_name or "").strip()
    if not raw:
        return [default] if default else []
    chain = [m.strip() for m in raw.split(",") if m.strip()]
    return chain or ([default] if default else [])


class AgentConfig(Base):
    id: str = ""
    role: str = ""
    name: str = ""
    defaults: bool = False
    model_name: str = "qwen3.7-plus"
    provider: str = "auto"  # Provider name (e.g. "anthropic", "openrouter") or "auto" for auto-detection
    max_tokens: int = 8192
    context_max_tokens: int = Field(
        default=8192,
        validation_alias=AliasChoices("contextMaxTokens"),
    )
    context_max_history_turns: int = Field(
        default=5,
        validation_alias=AliasChoices("contextMaxHistoryTurns", "context_max_history_turns"),
    )
    context_summary_max_length: int = Field(
        default=150,
        validation_alias=AliasChoices("contextSummaryMaxLength", "context_summary_max_length"),
    )
    temperature: float = 0.1
    max_tool_iterations: int = 20
    # Deprecated compatibility field: accepted from old configs but ignored at runtime.
    memory_window: int | None = Field(default=None, exclude=True)
    max_same_tool_calls: ClassVar[int] = 3
    max_continuation_attempts: ClassVar[int] = 3
    max_compact_attempts: ClassVar[int] = 2
    # 传输层重试参数已上移至 llm.*（LLMConfig，P1 韧性层），此处不再保留
    llm_stream_timeout_seconds: ClassVar[float] = 300.0  # 单次 LLM 流式调用总超时（秒）
    max_steps: int = Field(
        default=20,
        validation_alias=AliasChoices("maxSteps", "max_steps"),
    )  # 一次turn的最大llm推理步数

    # ── P4 多智能体（docs/SystemApp架构设计.md §10）：AgentConfig 扩展为 AgentSpec 超集，
    description: str = ""  # 给规划智能体的派活描述（subagent 工具 description 来源）
    tools: list[str] | None = None  # 工具 allowlist；None=全部
    skills: list[str] | None = None  # skill allowlist；None=全部
    # 智能体模型即上方 model 字段（无场景维度覆盖；多智能体 = agents[] 每项各自配 model）
    memory: AgentMemoryPolicy = Field(default_factory=AgentMemoryPolicy)

    @property
    def context_window_tokens(self) -> int:
        return self.context_max_tokens

    @property
    def resolved_model_name(self) -> str:
        chain = self.resolved_model_name_chain
        return chain[0] if chain else ""

    @property
    def resolved_model_name_chain(self) -> list[str]:
        return split_model_chain(self.model_name)


class ProviderConfig(Base):
    """LLM provider configuration."""

    api_key: str = ""
    api_base: str | None = None
    # model_name: str | None = None
    extra_headers: dict[str, str] | None = None  # Custom headers (e.g. APP-Code for AiHubMix)


class ProvidersConfig(Base):
    """Configuration for LLM providers."""

    custom: ProviderConfig = Field(default_factory=ProviderConfig)  # Any OpenAI-compatible endpoint
    openai: ProviderConfig = Field(default_factory=ProviderConfig)
    deepseek: ProviderConfig = Field(default_factory=ProviderConfig)
    zhipu: ProviderConfig = Field(default_factory=ProviderConfig)
    dashscope: ProviderConfig = Field(default_factory=ProviderConfig)
    siliconflow: ProviderConfig = Field(default_factory=ProviderConfig)
    vllm: ProviderConfig = Field(default_factory=ProviderConfig)


class EmbeddingConfig(Base):
    model_name: str = "text-embedding-v4"
    model_path: str = Field(
        default="",
        validation_alias=AliasChoices("modelPath", "model_path"),
    )
    max_text_length: int = Field(
        default=8000,
        validation_alias=AliasChoices("maxTextLength", "max_text_length"),
    )
    api_timeout_seconds: int = Field(
        default=300,
        validation_alias=AliasChoices("apiTimeoutSeconds", "api_timeout_seconds", "apiTimeout"),
    )
    dimensions: int = 512
    # 熔断：连续失败 N 批打开，冷却期后半开探测（与 LLM/工具级同构）
    breaker_failure_threshold: int = Field(
        default=3,
        validation_alias=AliasChoices("breakerFailureThreshold", "breaker_failure_threshold"),
    )
    breaker_recovery_timeout_seconds: float = Field(
        default=60.0,
        validation_alias=AliasChoices("breakerRecoveryTimeoutSeconds", "breaker_recovery_timeout_seconds"),
    )

    @property
    def embedding_path(self) -> str:
        return self.model_path or self.model_name


class HeartbeatConfig(Base):
    """Heartbeat service configuration."""

    enabled: bool = True
    interval_s: int = 30 * 60  # 30 minutes


class GatewayConfig(Base):
    """Gateway/server configuration."""

    host: str = "0.0.0.0"
    port: int = 18790
    heartbeat: HeartbeatConfig = Field(default_factory=HeartbeatConfig)


#  tool -------------------------
class ToolCircuitConfig(Base):
    """工具/数据源级熔断（P0-2）。

    只统计基础设施类失败（异常/超时/连接与资源错误）；SQL 语法、参数错误等
    业务失败仅上报指标与日志，不计入熔断，避免用户连续写错 SQL 触发工具不可用。
    """

    enabled: bool = True
    failure_threshold: int = 5  # 连续基础设施失败次数阈值
    recovery_timeout_seconds: float = 30.0  # OPEN 冷却期
    half_open_max_calls: int = 2  # 半开探测名额
    half_open_success_rate: float = 0.5  # 探测成功率达标即闭合
    timeout_seconds: float = 0.0  # 单次工具执行超时；0=不启用（沿用工具内部超时）


class ToolsConfig(Base):
    """Tools configuration."""

    excluded: list = Field(default_factory=list)
    persist_threshold: int = Field(default=30000)  # 持久化阈值
    preview_chars: int = Field(default=2000)  # 展示长度
    circuit: ToolCircuitConfig = Field(default_factory=ToolCircuitConfig)  # 工具级熔断
    max_calls_per_tool: int = Field(
        default=20,
        validation_alias=AliasChoices("maxCallsPerTool", "max_calls_per_tool"),
    )  # 同工具单请求调用次数上限（0=关闭；超限由 BEFORE_TOOL_CALL 配额守卫阻断）
    execution_mode: str = Field(
        default="parallel",
        validation_alias=AliasChoices("executionMode", "execution_mode"),
    )  # parallel=全部并行（默认），sequential=全部串行；dispatch_agent 两模式下都走 agent_slots
    max_concurrency: int = Field(
        default=5,
        validation_alias=AliasChoices("maxConcurrency", "max_concurrency"),
    )  # 进程级工具执行并发上限（含子 agent 内部工具，两级信号量隔离防死锁）
    # exec: ExecToolConfig = Field(default_factory=ExecToolConfig)
    # restrict_to_workspace: bool = False  # If true, restrict all tool access to workspace directory
    # mcp_servers: dict[str, MCPServerConfig] = Field(default_factory=dict)


class RetentionConfig(Base):
    """过期数据清理（schedule/retention.py 消费，每日执行一次）。"""

    enabled: bool = True
    interval_seconds: int = Field(
        default=3600,
        validation_alias=AliasChoices("intervalSeconds", "interval_seconds"),
    )  # 调度检查间隔；命中"每天一次"才真正执行清理


class SemanticConfig(Base):
    """语义层检索参数（元数据卡片召回 + JOIN 路径 + 指标）。"""

    enabled: bool = True
    recall_top_k: int = 8  # 表卡召回条数（注入 prompt 的上限）
    metric_top_k: int = 5  # 指标卡召回条数
    verified_query_top_k: int = 3  # few-shot 示例条数
    hybrid_vector_weight: float = 0.7  # 混合检索向量权重，其余给关键词
    min_score: float = 0.25  # 召回分数下限（低于则丢弃）
    max_join_hops: int = 3  # JOIN 路径最大跳数
    context_max_chars: int = 6000  # 语义上下文注入 prompt 的字符预算
    embed_timeout_seconds: float = 30.0  # 查询向量化超时，超时降级为关键词召回


# memory ----------------------------------
class MemorySearchConfig(Base):
    """记忆检索配置：混合召回（向量+关键词）+ 三因子重排（语义/时间/类型）"""

    enabled: bool = Field(default=True)
    top_k: int = Field(
        default=10,
        validation_alias=AliasChoices("topK", "top_k", "searchTopK"),
    )  # 兼容旧字段；向量召回条数以 recall_top_n 为准
    recall_top_n: int = Field(
        default=24,
        validation_alias=AliasChoices("recallTopN", "recall_top_n"),
    )  # 向量通道召回条数 N（§5.2：N 明显大于最终注入条数，重排才有意义）
    score_threshold: float = Field(
        default=0.45,
        validation_alias=AliasChoices("scoreThreshold", "score_threshold", "searchScoreThreshold"),
    )  # 向量原始相似度下限
    keyword_top_k: int = Field(
        default=10,
        validation_alias=AliasChoices("keywordTopK", "keyword_top_k"),
    )  # 关键词通道召回条数
    # 三因子重排权重（语义 / 时间衰减 / 类型），和为 1
    rerank_vector_weight: float = Field(
        default=0.7, validation_alias=AliasChoices("rerankVectorWeight", "rerank_vector_weight")
    )
    rerank_time_weight: float = Field(
        default=0.2, validation_alias=AliasChoices("rerankTimeWeight", "rerank_time_weight")
    )
    rerank_type_weight: float = Field(
        default=0.1, validation_alias=AliasChoices("rerankTypeWeight", "rerank_type_weight")
    )
    time_decay_half_life_days: int = Field(
        default=30,
        validation_alias=AliasChoices("timeDecayHalfLifeDays", "time_decay_half_life_days"),
    )  # 时间衰减半衰期：0.5^(age_days/half_life)
    hot_token_budget: int = Field(
        default=2500,
        validation_alias=AliasChoices("hotTokenBudget", "hot_token_budget"),
    )  # hot 层注入 token 预算（§5.4 B1 建议值，需按上下文压测调整）
    warm_token_budget: int = Field(
        default=8192,
        validation_alias=AliasChoices("warmTokenBudget", "warm_token_budget"),
    )  # warm 层注入 token 预算
    hot_load_timeout_ms: int = Field(
        default=200,
        validation_alias=AliasChoices("hotLoadTimeoutMs", "hot_load_timeout_ms"),
    )  # hot 加载超时（§9 建议值），超时降级为无 hot 注入
    warm_load_timeout_ms: int = Field(
        default=1500,
        validation_alias=AliasChoices("warmLoadTimeoutMs", "warm_load_timeout_ms"),
    )  # warm 召回超时，超时降级为无 warm 注入（F-1：500ms 对 embedding 网络往返过紧，实测零注入）


class MemoryTriggerConfig(Base):
    """提炼触发两级漏斗（P1-2，§4.1）：轻量信号判断 → 双路阈值触发 LLM 提炼"""

    enabled: bool = Field(default=True)
    signal_threshold: int = Field(
        default=5,
        validation_alias=AliasChoices("signalThreshold", "signal_threshold"),
    )  # pending_signals 达到即触发
    token_threshold: int = Field(
        default=3000,
        validation_alias=AliasChoices("tokenThreshold", "token_threshold"),
    )  # pending_tokens 达到即触发（长文档场景不被轮次掩盖）
    idle_trigger_minutes: int = Field(
        default=30,
        validation_alias=AliasChoices("idleTriggerMinutes", "idle_trigger_minutes"),
    )  # 有信号且距上次提炼超过该分钟数即触发
    stale_scan_minutes: int = Field(
        default=15,
        validation_alias=AliasChoices("staleScanMinutes", "stale_scan_minutes"),
    )  # 兜底扫描：有积压信号且超过该分钟数未处理则补投


class MemoryFlushConfig(Base):
    """记忆写入/生命周期配置（条件触发离线提取 + 衰减归档）"""

    enabled: bool = Field(default=True)
    model_name: str | None = Field(default=None)  # 离线提取小模型；空则用默认模型
    extract_max_concurrency: int = Field(default=2)  # 离线 LLM 并发上限（信号量隔离，避免挤占在线对话资源）

    consolidate_hour: int = Field(default=3)  # 每日整理/衰减/对账任务触发小时（24h 制）
    decay_days: int = Field(
        default=30,
        validation_alias=AliasChoices("decayDays", "decay_days"),
    )  # 未访问软删除天数
    archive_days: int = Field(
        default=90,
        validation_alias=AliasChoices("archiveDays", "archive_days"),
    )  # 归档天数（导出 + valid_to 置位；软删后再满 archive_days-decay_days 天）
    hot_max_entries: int = Field(
        default=80,
        validation_alias=AliasChoices("hotMaxEntries", "hot_max_entries"),
    )  # hot 层写入期条数硬上限（§5.4：达限拒绝写入转投 consolidate）
    hot_compress_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices("hotCompressEnabled", "hot_compress_enabled"),
    )  # P2-2：consolidate 时对超阈值 hot 层做 LLM 同类压缩
    hot_compress_threshold_ratio: float = Field(
        default=0.8,
        validation_alias=AliasChoices("hotCompressThresholdRatio", "hot_compress_threshold_ratio"),
    )  # active 条数达 hot_max_entries 的该比例才触发压缩（压到阈值下即停，不追极简）
    hot_compress_exclude_types: str = Field(
        default="hard_constraint",
        validation_alias=AliasChoices("hotCompressExcludeTypes", "hot_compress_exclude_types"),
    )  # 逗号分隔：不参与压缩的类型（硬约束语义丢失风险大，默认豁免）
    # v1 写入判重阈值：v2 已移除写入时 LLM 判重，字段暂留避免旧配置文件报错
    shortDuplicatedScoreThreshold: float = Field(default=0.90)
    longMatchesScoreThreshold: float = Field(default=0.7)
    longMatchesTopK: int = Field(default=3)


class MemoryConfig(Base):
    search: MemorySearchConfig = Field(default_factory=MemorySearchConfig)
    store: MemoryFlushConfig = Field(default_factory=MemoryFlushConfig)
    trigger: MemoryTriggerConfig = Field(default_factory=MemoryTriggerConfig)
    extract_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices("extractEnabled", "extract_enabled"),
    )  # 后台提炼总开关：关闭后既不投递 warm_extract，也不执行已入队任务


class MonitorStorageConfig(Base):
    enabled: bool = Field(default=True)
    persistSpans: bool = Field(default=True)
    persistSessionMetrics: bool = Field(default=True)
    persistTurnMetrics: bool = Field(default=True)
    useRedisWindows: bool = Field(default=True)


class MonitorAlertLevel(str):
    WARN = "WARN"
    ERROR = "ERROR"


class MonitorLatencyWindowRuleConfig(Base):
    enabled: bool = Field(default=True)
    level: str = Field(default=MonitorAlertLevel.WARN)
    windowSize: int = Field(default=5)
    thresholdSeconds: int = Field(default=10)


class MonitorLatencyThresholdRuleConfig(Base):
    enabled: bool = Field(default=True)
    level: str = Field(default=MonitorAlertLevel.ERROR)
    thresholdSeconds: int = Field(default=60)


class MonitorRatioRuleConfig(Base):
    enabled: bool = Field(default=True)
    level: str = Field(default=MonitorAlertLevel.WARN)
    thresholdRatio: float = Field(default=0.90)


class MonitorConsecutiveFailureRuleConfig(Base):
    enabled: bool = Field(default=True)
    level: str = Field(default=MonitorAlertLevel.ERROR)
    thresholdCount: int = Field(default=3)


class MonitorTurnThresholdRuleConfig(Base):
    enabled: bool = Field(default=True)
    level: str = Field(default=MonitorAlertLevel.WARN)
    thresholdTurns: int = Field(default=50)


class MonitorAlertRulesConfig(Base):
    llmAvgLatencyLast5: MonitorLatencyWindowRuleConfig = Field(
        default_factory=MonitorLatencyWindowRuleConfig,
        validation_alias=AliasChoices("llmAvgLatencyLast5", "llmLast5AvgLatency"),
    )
    llmSingleTimeout: MonitorLatencyThresholdRuleConfig = Field(
        default_factory=MonitorLatencyThresholdRuleConfig,
        validation_alias=AliasChoices("llmSingleTimeout", "llmInvokeLatency"),
    )
    tokenQuotaUsage: MonitorRatioRuleConfig = Field(
        default_factory=MonitorRatioRuleConfig,
        validation_alias=AliasChoices("tokenQuotaUsage", "TokenUsagePercent"),
    )
    toolConsecutiveFailures: MonitorConsecutiveFailureRuleConfig = Field(
        default_factory=MonitorConsecutiveFailureRuleConfig,
        validation_alias=AliasChoices("toolConsecutiveFailures", "ToolContinueFailCount"),
    )
    sessionMaxTurns: MonitorTurnThresholdRuleConfig = Field(
        default_factory=MonitorTurnThresholdRuleConfig,
        validation_alias=AliasChoices("sessionMaxTurns", "TurnMax"),
    )


class MonitorConfig(Base):
    enabled: bool = Field(default=True)
    storage: MonitorStorageConfig = Field(default_factory=MonitorStorageConfig)
    alerts: MonitorAlertRulesConfig = Field(default_factory=MonitorAlertRulesConfig)


class TraceConfig(Base):
    """全链路追踪配置（telemetry schema，docs/链路追踪设计.md §9）。"""

    enabled: bool = True  # 总开关（关闭则监听器全部空转）
    payload_max_chars: int = Field(
        default=32768,
        validation_alias=AliasChoices("payloadMaxChars", "payload_max_chars"),
    )  # 单字段字符上限（messages/sql/result 等），超长截断并标 truncated
    rows_preview_limit: int = Field(
        default=20,
        validation_alias=AliasChoices("rowsPreviewLimit", "rows_preview_limit"),
    )  # execute_postgresql rows_preview 最大行数
    flush_batch_size: int = Field(
        default=200,
        validation_alias=AliasChoices("flushBatchSize", "flush_batch_size"),
    )  # 落库攒批大小
    queue_size: int = Field(
        default=2000,
        validation_alias=AliasChoices("queueSize", "queue_size"),
    )  # 待写入记录上限；满队列丢弃观测数据，不阻塞业务
    flush_interval_seconds: float = Field(
        default=0.5,
        validation_alias=AliasChoices("flushIntervalSeconds", "flush_interval_seconds"),
    )  # 首条记录后的攒批窗口
    retry_delay_seconds: float = Field(
        default=1.0,
        validation_alias=AliasChoices("retryDelaySeconds", "retry_delay_seconds"),
    )  # 单批首次失败后的重试等待
    flush_timeout_seconds: float = Field(
        default=5.0,
        validation_alias=AliasChoices("flushTimeoutSeconds", "flush_timeout_seconds"),
    )  # 会话结束等待当前写入水位的上限
    shutdown_timeout_seconds: float = Field(
        default=10.0,
        validation_alias=AliasChoices("shutdownTimeoutSeconds", "shutdown_timeout_seconds"),
    )  # 进程关闭时排空队列的上限
    retention_days: int = Field(
        default=30,
        validation_alias=AliasChoices("retentionDays", "retention_days"),
    )  # telemetry 数据保留天数（retention scheduler 消费）
    capture_content: bool = Field(
        default=True,
        validation_alias=AliasChoices("captureContent", "capture_content"),
    )  # 是否记录输入输出内容（false 只留元数据）


class CompactConfig(Base):
    max_tool_result_tokens: int = Field(
        default=3000,
        validation_alias=AliasChoices("maxToolResultTokens", "max_tool_result_tokens"),
    )
    model_name: str | None = Field(default=None)

    protect_last_n_results: int = Field(default=5)
    # Leader 会话历史注入 token 预算：超出从最旧截断，更早轮次由会话摘要兜底承载
    leader_history_budget_tokens: int = Field(
        default=2500,
        validation_alias=AliasChoices("leaderHistoryBudgetTokens", "leader_history_budget_tokens"),
    )
    # 单次摘要提取最多喂入的消息条数（水位增量超限时取最近 N 条，水位只推进到实际喂入范围）
    summary_extract_max_messages: int = Field(
        default=200,
        validation_alias=AliasChoices("summaryExtractMaxMessages", "summary_extract_max_messages"),
    )
    # 统一预算分配器总预算比例：总预算 = context_max_tokens × 该比例（预留输出 max_tokens 与安全余量）
    context_budget_ratio: float = Field(
        default=0.85,
        validation_alias=AliasChoices("contextBudgetRatio", "context_budget_ratio"),
    )
    # tools schema 占总预算比例（函数调用契约，超限只截描述不删工具）
    tool_budget_ratio: float = Field(
        default=0.15,
        validation_alias=AliasChoices("toolBudgetRatio", "tool_budget_ratio"),
    )
    # 单个工具描述的最大字符数（第一级瘦身）
    tool_description_max_chars: int = Field(
        default=240,
        validation_alias=AliasChoices("toolDescriptionMaxChars", "tool_description_max_chars"),
    )


class ModelsConfig(Base):
    name: str = Field(default="qwen3.8-flash")
    provider: str = Field(default="dashscope")


class LLMConfig(Base):
    """LLM 调用韧性层参数（P1：重试/熔断/降级，见 docs/LLM调用设计方案.md §5-§6）"""

    max_attempts: int = Field(
        default=2,
        validation_alias=AliasChoices("maxAttempts", "max_attempts"),
    )  # 单模型瞬态错误重试上限（不含首次）；重试耗尽后切 fallback 模型
    backoff_base_seconds: float = Field(
        default=0.5,
        validation_alias=AliasChoices("backoffBaseSeconds", "backoff_base_seconds"),
    )  # 指数退避基数
    backoff_max_seconds: float = Field(
        default=8.0,
        validation_alias=AliasChoices("backoffMaxSeconds", "backoff_max_seconds"),
    )  # 退避上限（Retry-After 超过该值时按该值封顶）
    breaker_failure_threshold: int = Field(
        default=5,
        validation_alias=AliasChoices("breakerFailureThreshold", "breaker_failure_threshold"),
    )  # 连续失败阈值（CLOSED→OPEN）
    breaker_recovery_timeout_seconds: float = Field(
        default=30.0,
        validation_alias=AliasChoices("breakerRecoveryTimeoutSeconds", "breaker_recovery_timeout_seconds"),
    )  # OPEN 冷却期，到期转 HALF_OPEN 放行探测
    breaker_half_open_max_calls: int = Field(
        default=2,
        validation_alias=AliasChoices("breakerHalfOpenMaxCalls", "breaker_half_open_max_calls"),
    )  # 半开态并发探测数上限
    breaker_half_open_success_rate: float = Field(
        default=0.5,
        validation_alias=AliasChoices("breakerHalfOpenSuccessRate", "breaker_half_open_success_rate"),
    )  # 探测成功率达标则闭合


class SessionConfig(Base):
    """SessionPool 组件配置（会话池参数由组件自读 config.session，与智能体配置解耦）。"""

    max_sessions: int = Field(default=100)  # session pool 的 session 最多个数
    idle_timeout_seconds: int = Field(default=1800)  # session 空闲 30 分钟即清除
    cleanup_interval_seconds: int = Field(default=300)  # 每隔 5 分钟进行一次闲置 session 清理
    swap_idle_seconds: int = Field(
        default=300
    )  # P3：闲置超过该秒数且无在途任务的会话卸载 chat_messages（须远小于 idle_timeout_seconds）
    grace_stop_seconds: int = Field(default=2.0)  # session中任务优雅停止时间
    history_days: int = Field(default=7)  # 前端历史会话列表展示窗口（天，0=不限）
    chat_message_days: int = Field(default=30)  # 对话消息保留期（仅删已被记忆提炼覆盖的行）
    session_days: int = Field(default=30)  # 会话保留期：超期未更新的会话目录（含大输出）整体删除


class MultiAgentsConfig(Base):
    """多Agent参数。"""

    max_parallel: int = Field(default=3)  # 批量派发并行执行上限（同批子任务最大并发数）
    enabled: bool = Field(default=True)  # 是否启用多agent自动模式，默认是，单agent模式后续再定
    replan_max: int = Field(default=2)  # Critic 驳回后局部重规划上限（第二期启用）
    plan_confirm: bool = Field(default=False)  # 计划 human-in-the-loop 确认（第二期 interrupt）
    checkpointer_enabled: bool = Field(default=True)  # MySQL checkpointer（复杂任务中断恢复）
    artifact_ttl_hours: int = Field(default=24)  # 中间产物（结果集 DataFrame 等）Redis 缓存 TTL
    df_spill_threshold_mb: int = Field(default=50)  # 产物序列化超过该阈值落盘 parquet，否则进 Redis


class EvalConfig(Base):
    """评测平台参数（P0-2：API 触发 → 内部重放 → 评分 → 汇总）。

    重放走内部端点 /ai/internal/chat/gen（X-Internal-Token 服务间凭证），
    不再依赖用户 JWT 登录；评测会话落在独立租户（userId=0）。
    """

    enabled: bool = False  # 后台评测执行总开关（默认关：评测体系待重新规划，避免消耗模型额度）
    base_url: str = ""  # 空则按 shared settings 的 host:port 自动拼
    internal_token: str = "codegenx-eval-internal"  # 内部端点凭证（部署时须更换；留空禁用内部端点）
    app_id: str = "app_0001"
    timeout_seconds: float = Field(default=180.0)  # 单题一次对话的总超时
    interval_seconds: float = Field(default=0.0)  # 逐题间隔（限流用）
    # ── 新评估方案（docs/标准题集设计.md 第 4 章）──
    sql_timeout_seconds: float = Field(default=30.0)  # 单条 SQL 执行超时（设计 4.2）
    max_result_rows: int = Field(default=1000)  # 单次结果硬上限，超过的题不允许入库（设计 4.2）
    default_window: int = Field(default=200)  # 比对行数上限默认值（设计 4.3 rows.window）
    efficiency_cost_ratio_threshold: float = Field(default=2.0)  # pred/gold 计划成本超此倍数标 high（设计 4.4）
    queue_poll_seconds: float = Field(default=3.0)  # 任务队列轮询间隔（worker 空闲时扫描待执行任务的周期）
    trace_wait_seconds: float = Field(default=15.0)  # 重放后等待 trace 落库的超时（trace 异步 flush）


class HitlConfig(Base):
    """Human-in-the-loop 审批闸门（P0-3：高风险工具调用执行前挂起等人工确认）。"""

    enabled: bool = True  # 总开关；关闭则所有调用直接放行
    timeout_seconds: float = Field(default=1800.0)  # 超时未处理自动拒绝（30 分钟，防止请求永久挂起）
    auto_approve: bool = Field(default=False)  # 评测/压测重放可打开，避免阻塞等人
    require_write: bool = True  # 写文件/写 SQL/执行命令需审批
    require_cross_schema: bool = True  # 访问当前数据集之外的 schema 需审批
    require_export: bool = True  # 结果落盘/导出需审批
    require_full_scan: bool = False  # 无 WHERE 无 LIMIT 或 LIMIT 超阈值需审批（默认关：小表全扫属正常分析）
    max_scan_rows: int = Field(default=1_000_000)  # LIMIT 行数阈值（超过视为大范围扫描）
    # ── 通用用户交互（ask_user 工具，请求内阻塞等用户回复；与审批共用 UserAskGate） ──
    ask_enabled: bool = True  # 关闭则 ask_user 直接返回未答（agent 按默认假设继续）
    ask_timeout_seconds: float = Field(default=120.0)  # 超时未回复返回未答（agent 按默认假设继续）


class CriticConfig(Base):
    """Critic 审查闭环（P0-6 Reflection：终答前质量审查，fail 最多重派 max_retry 次）。"""

    enabled: bool = Field(default=False)  # 默认关（额外一次 LLM 调用），评测对比时再开
    max_retry: int = Field(
        default=1,
        validation_alias=AliasChoices("maxRetry", "max_retry"),
    )  # 审查不通过时最多重派次数（禁止无限循环）
    model_name: str = Field(
        default="",
        validation_alias=AliasChoices("modelName", "model_name"),
    )  # 逗号分隔模型链；空则用默认模型
    min_answer_chars: int = Field(
        default=60,
        validation_alias=AliasChoices("minAnswerChars", "min_answer_chars"),
    )  # 答复短于此长度不审（寒暄/一句话直答）


class GuardrailConfig(Base):
    """输出护轨（P1-3：PII 脱敏 / 无依据数字检测 / 越权表名拦截，挂 AFTER_LLM_INVOKE）。"""

    enabled: bool = True  # 总开关
    pii_mask_enabled: bool = True  # 手机号/邮箱/身份证打码（就地改写答复）
    ungrounded_number_check: bool = True  # 本轮无工具证据却输出统计数字 → 告警
    cross_schema_check: bool = True  # 答复含 SQL 且引用非白名单 schema → 追加警示


class QaRouteConfig(Base):
    """问数路由层（docs/问数设计.md §3.1）：入口 agent 选型 + LLM 分类兜底。

    Stage1 硬规则（0 LLM）→ Stage2 LLM 单次结构化分类兜底 → Stage3 纯代码裁决。
    路由结果（RouteDecision）落 RuntimeSessionState.route_decision，
    execute_request 按其选型入口 agent（fast/followup → qa_leader，其余 → leader）。
    """

    enabled: bool = True
    # Stage2 LLM 兜底分类模型链（逗号分隔）；空则用默认模型
    model_name: str = Field(
        default="",
        validation_alias=AliasChoices("modelName", "model_name"),
    )
    # readiness 运行时缓存 TTL 秒（数据集粒度：等级 + 是否登记行权限策略；
    # 语义层采集/策略变更后按 TTL 自然过期，路由侧不主动失效）
    readiness_ttl_seconds: int = Field(
        default=300,
        validation_alias=AliasChoices("readinessTtlSeconds", "readiness_ttl_seconds"),
    )


class QaVerifyConfig(Base):
    """结果校验：执行后与快照/期望做指纹比对 + G4 数据就绪 + G12 数值合理性。"""

    enabled: bool = True
    relative_tolerance: float = Field(
        default=0.005,
        validation_alias=AliasChoices("relativeTolerance", "relative_tolerance"),
    )  # 数值比对相对误差
    # G4 数据就绪（编译期新鲜度门禁）总开关：开启后编译时对意图涉及的指标/维度/过滤表
    # 按约定批次列（update_time/etl_date 等）探测最新写入时间
    # （semantic.readiness.freshness.probe_freshness，多一次业务库探测），
    # 注入门禁上下文 table_freshness；查询结束日超出最新数据日即报 E_DATA_NOT_READY。
    # 默认关：避免每次编译多一次业务库探测；灰度数据集打开后生效。
    freshness_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices("freshnessEnabled", "freshness_enabled"),
    )
    # G4 新鲜度容忍天数：查询结束日 - 表最新可用数据日 ≤ 该值视为数据已就绪（当天/隔天批次可容忍），
    # 超过则拒绝编译并提示最新可用区间。
    freshness_tolerance_days: int = Field(
        default=1,
        validation_alias=AliasChoices("freshnessToleranceDays", "freshness_tolerance_days"),
    )
    # G12 数值合理性：比率/计数/小基数/波动阈值
    small_sample_rows: int = Field(
        default=20,
        validation_alias=AliasChoices("smallSampleRows", "small_sample_rows"),
    )  # 低于该行数标注"小基数仅供参考"
    volatility_ratio: float = Field(
        default=0.5,
        validation_alias=AliasChoices("volatilityRatio", "volatility_ratio"),
    )  # 同环比两期变化超该比例附基数提示


class QaDisambiguateConfig(Base):
    """B1 消歧配置（docs/问数设计.md §5.2）。

    阈值为初值，Phase C 用题集歧义子集扫描标定后收紧；代价非对称，整体偏「多问」。
    """

    enabled: bool = True  # 消歧总开关（关时直接返回召回 top1，仍走三档决策的阈值判断）
    rerank_enabled: bool = True  # LLM listwise rerank 开关，关闭则纯召回序决策
    rerank_model: str = ""  # rerank 模型链（逗号分隔），空回落默认模型
    tau_abs: float = Field(
        default=0.85, validation_alias=AliasChoices("tauAbs", "tau_abs")
    )  # top1 绝对分门槛，低于则信号不足
    tau_delta: float = Field(
        default=0.10, validation_alias=AliasChoices("tauDelta", "tau_delta")
    )  # s1-s2 差门槛，低于则头两名难分
    tau_ask: float = Field(
        default=0.60, validation_alias=AliasChoices("tauAsk", "tau_ask")
    )  # 触发澄清的 top1 第二门槛（Δ 极小或 s1 低时用）


class QaConfig(Base):
    """Contract-first 问数层配置（docs/问答设计.md §11.1）。"""

    enabled: bool = False  # 总开关，默认关（契约链路需先完成语义层就绪）
    default_limit: int = 100  # 未显式指定时的 LIMIT
    max_limit: int = 1000  # LIMIT 硬上限
    max_clarify: int = 2  # 单轮最多澄清次数
    clarify_timeout_seconds: int = Field(
        default=180,
        validation_alias=AliasChoices("clarifyTimeoutSeconds", "clarify_timeout_seconds"),
    )  # 澄清等待超时
    timezone: str = "Asia/Shanghai"  # 时间语义默认时区
    default_basis: str = "natural"  # 默认口径：natural / rolling
    default_preset: str = "last_30d"  # 未给时间且有 default_time_field 时的补全预设
    snapshot_keep_turns: int = Field(
        default=3,
        validation_alias=AliasChoices("snapshotKeepTurns", "snapshot_keep_turns"),
    )  # 追问复用的最近契约轮数
    # B6 按数据集灰度：非空时仅列表内数据集可走契约链路（数据源名或 db.schema 任一命中）；
    # 空 = 全量放行。首版灰度 car_biz，Phase C go/no-go 达标后清空全量开放。
    gray_datasets: list[str] = Field(
        default_factory=list,
        validation_alias=AliasChoices("grayDatasets", "gray_datasets"),
    )
    route: QaRouteConfig = Field(default_factory=QaRouteConfig)
    verify: QaVerifyConfig = Field(default_factory=QaVerifyConfig)
    disambiguate: QaDisambiguateConfig = Field(default_factory=QaDisambiguateConfig)


class Config(BaseSettings):
    agents: list[AgentConfig] = Field(default_factory=list)
    providers: ProvidersConfig = Field(default_factory=ProvidersConfig)
    models: list[ModelsConfig] = Field(default_factory=lambda: [ModelsConfig()])
    # 模型选择由各使用模型的组件从自身配置解析（agents[].model /
    # compact.model_name / memory.store.model_name），不再有全局场景路由
    llm: LLMConfig = Field(default_factory=LLMConfig)
    embedding: EmbeddingConfig = Field(default_factory=EmbeddingConfig)
    gateway: GatewayConfig = Field(default_factory=GatewayConfig)
    tools: ToolsConfig = Field(default_factory=ToolsConfig)
    semantic: SemanticConfig = Field(default_factory=SemanticConfig)
    qa: QaConfig = Field(default_factory=QaConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    monitor: MonitorConfig = Field(default_factory=MonitorConfig)
    trace: TraceConfig = Field(default_factory=TraceConfig)
    retention: RetentionConfig = Field(default_factory=RetentionConfig)
    compact: CompactConfig = Field(default_factory=CompactConfig)
    session: SessionConfig = Field(default_factory=SessionConfig)
    multi_agents: MultiAgentsConfig = Field(default_factory=MultiAgentsConfig)
    eval_config: EvalConfig = Field(default_factory=EvalConfig, alias="eval")
    hitl: HitlConfig = Field(default_factory=HitlConfig)
    critic: CriticConfig = Field(default_factory=CriticConfig)
    guardrail: GuardrailConfig = Field(default_factory=GuardrailConfig)

    def get_default_agent(self) -> AgentConfig:
        if not self.agents:
            return AgentConfig()
        for agent in self.agents:
            if agent.defaults:
                return agent
        return self.agents[0]

    def get_agent(self, identifier: str | None = None) -> AgentConfig:
        if not self.agents:
            return AgentConfig()
        if identifier:
            normalized = str(identifier).strip().lower()
            for agent in self.agents:
                if normalized in {str(agent.id).strip().lower(), str(agent.name).strip().lower()}:
                    return agent
        return self.get_default_agent()

    def get_provider(self, provider_name: str | None = None) -> ProviderConfig:
        normalized = str(provider_name or "").strip().lower()
        if normalized and hasattr(self.providers, normalized):
            return getattr(self.providers, normalized)
        return self.providers.custom

    def get_provider_by_model_name(self, model_name: str | None = None) -> ProviderConfig:
        normalized = str(model_name or "").strip().lower()
        if normalized:
            for model in self.models:
                if normalized == str(model.name or "").strip().lower():
                    # get_provider 内部对无效 provider 名回落 custom，避免配置手误直接 AttributeError
                    return self.get_provider(model.provider)
        return self.providers.custom

    def get_provider_name_by_model_name(self, model_name: str | None = None) -> str:
        """模型名 → provider 名（client_registry 用作共享客户端的键）；未命中回落 custom。"""
        normalized = str(model_name or "").strip().lower()
        if normalized:
            for model in self.models:
                if normalized == str(model.name or "").strip().lower():
                    provider = str(model.provider or "").strip().lower()
                    if provider and hasattr(self.providers, provider):
                        return provider
        return "custom"

    def get_default_model(self) -> str:
        if not self.models:
            return ModelsConfig().name
        return self.models[0].name  # 默认选第一个


@lru_cache(maxsize=1)
def load_config(config_path: Path | None = None) -> Config:
    """
    Load configuration from file or create default.
    Args:
        config_path: Optional path to config file. Uses default if not provided.
    Returns:
        Loaded configuration object.
    """
    path = config_path or _CONFIG_PATH

    if path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            return Config.model_validate(data)
        except (json.JSONDecodeError, ValueError) as e:
            print(f"Warning: Failed to load config from {path}: {e}")
            print("Using default configuration.")

    return Config()


config = load_config()

if __name__ == "__main__":
    config = load_config()
    print(config)
