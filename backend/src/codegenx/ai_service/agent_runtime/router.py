"""问数路由器（docs/问数设计.md §3.1，B8 v2：三路由 + 用户直答 + 语义层先行）。

定位：**前置轻量节点（代码 + 单次 LLM 分类），不是子 agent**。
每轮在 AutoPlanManager.execute_request 内、入口 agent 实例化之前执行（每轮重判），
产出冻结的 RouteDecision。

v2 修订（2026-12-14）：
- **逃生链路撤销**：问数只走确定性契约链路（query_metric），自由 SQL 一律归 plan
  （通用 leader，其 raw SQL 打标/记缺口机制照旧）；escape / not_ready 路由删除；
- **语义层登记先行**：数据类问题先探测数据集是否登记且就绪（TTL 缓存），
  未登记/L0 直接排除 metric → plan（leader 可自由 SQL 探索），且省一次 LLM 调用；
- **followup 硬规则撤销**：追问不是独立路由——query_metric 的追问语义
  （intent 只带变化槽位 + 基线契约继承）天然覆盖追问；路由器只把"会话存在
  compiled 基线"作为上下文信号注入分类器；
- **plan 判定交给 LLM**：报告/归因/多步分析的判定强依赖会话上下文，
  仅凭 user_text 的正则硬规则不可靠（Anthropic《Building Effective Agents》：
  routing 的分类可由 LLM 或传统模型完成，前提是"分类准确"——不够准的类别
  就不该用硬规则硬猜）。

三阶段：
  Stage 1 硬规则（确定性，0 LLM）：chat 锚定寒暄（全匹配，误判趋零）→
          数据集解析 + 语义层登记探测（未登记/L0 → plan 短路）；
  Stage 2 LLM 单次结构化分类（metric|plan|chat），**带会话上下文**：
          最近若干轮对话（SessionContext.chat_messages）+ 数据集清单与就绪等级
          + 基线契约存在性；
  Stage 3 纯代码裁决：合并约束，本轮冻结；链路内失败按既有错误码降级，不重路由。

消费通道：
  ① RuntimeSessionState.route_decision（decision_id 全链归因）；
  ② execute_request 按 ROUTE_AGENT_MAP 选型入口 agent（metric → qa_leader）；
     ROUTE_USER 是路由策略而非 agent：不进 agent，prompt 直出用户（当前用于问数未选数据集）；
  ③ tool_guards 读 constraints 做工具级硬强制（fail-closed）。

原则：模型提议（分类），平台裁决（路由执行）。路由器自身失败一律 fail-open
回落通用 leader（route=auto），不阻塞主链路。
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from codegenx.ai_service.agent_runtime.runtime_state import RuntimeSessionState
from codegenx.ai_service.llm.resilience import resilient_invoke
from codegenx.ai_service.metric_query.snapshot import repository as snapshot_repo
from codegenx.ai_service.metric_query.snapshot.dto import ContractRecord
from codegenx.ai_service.semantic.datasource import datasource_service
from codegenx.ai_service.semantic.readiness.readiness_service import evaluate_datasource
from codegenx.ai_service.utils.config import config
from db.postgres.dataset_catalog import BizDatasetConfig
from db.postgres.orm_session import session_scope
from shared import log

# ── 路由枚举（v2：三路由 + 用户直答 + fail-open） ─────────────────────────

ROUTE_AUTO = "auto"  # 路由未启用/失败：维持旧行为（通用 leader，无约束）
ROUTE_METRIC = "metric"  # 问数链路：契约直出（qa_leader；含追问——基线继承在 query_metric 内）
ROUTE_PLAN = "plan"  # 规划链路：通用 leader 正常编排（自由 SQL 探索照旧，打标不丢）
ROUTE_CHAT = "chat"  # 闲聊直答：禁数据工具
ROUTE_USER = "user"  # 用户直答：不进 agent，prompt 直接作为终答下发（当前用于问数未选数据集）

# 入口 agent 静态选型映射（不做运行时 spec 变异）
ROUTE_AGENT_MAP: dict[str, str] = {
    ROUTE_METRIC: "qa_leader",
    ROUTE_PLAN: "leader",
    ROUTE_CHAT: "leader",
    ROUTE_AUTO: "leader",
}

# ── 约束常量（tool_guards 按名硬强制） ────────────────────────────────────

CONSTRAINT_INTENT_ONLY = "intent_only"  # 只许 query_metric 契约链路
CONSTRAINT_NO_RAW_SQL = "no_raw_sql"  # 禁 execute_postgresql / dispatch_agent
CONSTRAINT_NO_DATA_TOOLS = "no_data_tools"  # 闲聊：禁数据工具


@dataclass
class RouteDecision:
    """本轮路由决策（冻结，链路内失败按既有错误码降级，不重路由）。"""

    route: str = ROUTE_AUTO
    readiness: str = ""  # L0 / L1 / L2（数据集已知且登记时）
    dataset: str = ""  # 当前选择的数据集 full_name（未选择为空）
    constraints: list[str] = field(default_factory=list)
    signals: dict[str, Any] = field(default_factory=dict)
    decision_id: str = ""
    baseline_contract_id: int = 0  # 会话最近 compiled 契约 id（0=无基线；追问继承在 query_metric 内）
    prompt: str = ""  # ROUTE_USER 直出给用户的文本（其余路由为空）

    def to_trace(self) -> dict[str, Any]:
        """telemetry 投影（route/decision_id/signals 归因用，不含长文本）。"""
        return {
            "decision_id": self.decision_id,
            "route": self.route,
            "readiness": self.readiness,
            "dataset": self.dataset,
            "constraints": list(self.constraints),
            "signals": dict(self.signals),
        }


# ── Stage 1a：chat 锚定硬规则（全匹配短寒暄，误判趋零，省一次 LLM） ─────────

_CHAT_RE = re.compile(
    r"^(你好|您好|hi|hello|嗨|谢谢|感谢|再见|拜拜|你是谁|你叫什么|你能(做|干)什么|help|帮助)[!！。.？?\s]*$",
    re.IGNORECASE,
)
_CHAT_MAX_LEN = 20


def _looks_like_chat(text: str) -> bool:
    return len(text) <= _CHAT_MAX_LEN and bool(_CHAT_RE.search(text))


# ── 数据集解析 + 语义层登记探测（TTL 缓存） ────────────────────────────────


# key=full_name → (expire_ts, readiness_level)
_dataset_cache: dict[str, tuple[float, str]] = {}


def _dataset_cache_get(full_name: str) -> str | None:
    hit = _dataset_cache.get(full_name)
    if hit and hit[0] > time.time():
        return hit[1]
    if hit:
        _dataset_cache.pop(full_name, None)
    return None


async def _probe_readiness(dataset: BizDatasetConfig) -> str:
    """探测数据集语义层登记与就绪等级（带 TTL 缓存）。

    语义层数据源未登记 / 采集为空 / 探测失败 → "L0"（未登记，排除 metric）。
    """
    full_name = dataset.full_name
    cached = _dataset_cache_get(full_name)
    if cached is not None:
        return cached

    level = "L0"
    try:
        # 语义层按数据源名（db 名，如 'business'）登记，schema 用目录配置里的值
        ds_id, _ = await datasource_service.resolve_datasource(dataset.db)
        vo = await evaluate_datasource(ds_id, dataset.schema)
        level = str(vo.level or "L0")
    except Exception as exc:  # noqa: BLE001 —— 语义层未登记/查询失败按 L0（fail-closed）
        log.info("[qa_route] readiness 探测失败（按未登记）: {} | {}", full_name, exc)

    ttl = max(30, int(config.qa.route.readiness_ttl_seconds or 300))
    _dataset_cache[full_name] = (time.time() + ttl, level)
    return level


# ── 会话基线（分类器上下文信号 + decision 归因） ────────────────────────────


async def _latest_compiled_contract(session_id: str) -> ContractRecord | None:
    """同会话最近 1 条 compiled 契约（无则视为无基线）。"""
    try:
        async with session_scope() as db:
            rows = await snapshot_repo.load_recent_contract(db, session_id, k=1)
            return rows[0] if rows else None
    except Exception as exc:  # noqa: BLE001 —— 契约查询失败视为无基线
        log.info("[qa_route] 基线契约查询失败（视为无基线）: {}", exc)
        return None


# ── 会话上下文提取（Stage 2 分类器输入） ───────────────────────────────────

_HISTORY_TURNS = 6  # 最近对话条数（user/assistant）
_HISTORY_SNIPPET = 200  # 单条截断长度


def _recent_history(session_state: Any) -> list[dict[str, str]]:
    """从会话真相源取最近若干轮 user/assistant 文本（只读原始列表，不依赖 init_chat_messages）。

    生命周期依据：会话对象在 session_pool 跨请求驻留，turn 收尾
    add_assistant_message 后 chat_messages 即含上一轮完整历史（含 tool 消息）；
    execute_request 在路由前已 add_user_message（末条=本轮用户消息，剔除）。
    init_chat_messages（去末条/摘要水位/滤 tool）是 _prepare_agent 阶段为本轮
    prompt 组装服务的破坏性变换，不可提前调用（非幂等：二次去末条会误删历史）。
    路由读原始列表自行过滤即可——比过滤后更全，上下文可用性与主链路严格对齐
    （冷会话 chat_messages 为空属系统既有缺口：DB 快照回装未实现，leader 同样无历史）。
    """
    try:
        ctx = getattr(session_state, "context", None)
        msgs = list(getattr(ctx, "chat_messages", None) or [])
    except Exception:  # noqa: BLE001 —— 上下文不可得按空处理
        return []
    turns: list[dict[str, str]] = []
    for m in msgs[:-1]:  # 末条为本轮刚入史的用户消息，正文由 user_text 单独提供
        role = str(m.get("role") or "")
        if role not in ("user", "assistant"):
            continue
        content = str(m.get("content") or "").strip()
        if not content:
            continue
        turns.append({"role": role, "content": content[:_HISTORY_SNIPPET]})
    return turns[-_HISTORY_TURNS:]  # chat_messages 追加有序（旧→新），取最近 N 条时间正序


# ── Stage 2 LLM 单次结构化分类（带上下文） ─────────────────────────────────

_CLASSIFY_SYSTEM = (
    "你是数据分析系统的问数路由分类器。根据用户消息和最近对话上下文判断本轮请求属于哪一类，"
    "只输出 JSON，不要解释：\n"
    '{"route": "metric|plan|chat", "confidence": 0.0~1.0}\n'
    "route 取值定义：\n"
    "- metric：围绕已登记业务指标/维度的数据查询（查数、排名、筛选、同环比、占比、追问改条件），"
    "可给出结构化查询意图；对上一问的追问（'那华南呢''换成今年''只看前5'）也算 metric；\n"
    "- plan：需要多步分析、生成报告、归因解释、跨数据集综合、画图汇报、写代码处理文件等复杂任务，"
    "或涉及语义层未覆盖的探索性查询；\n"
    "- chat：寒暄、致谢、关于系统本身的元问题，与业务数据无关。\n"
    "判定原则：\n"
    "1. 必须结合最近对话理解指代与省略（'它/那/还是'等）；\n"
    "2. 拿不准 metric 还是 plan 时选 metric（契约链路失败会如实报错并引导，不会静默出错）；\n"
    "3. 拿不准是否数据问题时选 plan。"
)


def _extract_json(text: str) -> dict[str, Any] | None:
    """从 LLM 回复中提取首个 JSON 对象（容错 markdown 代码围栏）。"""
    raw = str(text or "").strip()
    if not raw:
        return None
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        payload = json.loads(raw[start : end + 1])
        return payload if isinstance(payload, dict) else None
    except json.JSONDecodeError:
        return None


async def _llm_classify(
    user_text: str,
    history: list[dict[str, str]],
    dataset: str,
    has_baseline: bool = False,
) -> tuple[str, float]:
    """Stage2：单次 LLM 结构化分类（带会话上下文）。

    失败降级：已选数据集 → metric（qa_leader 拒答路径无静默错误）；
    未选择 → plan（leader 通用兜底）。
    """
    cfg = config.qa.route
    chain = [m.strip() for m in str(cfg.model_name or "").split(",") if m.strip()] or [config.get_default_model()]
    ctx_lines = []
    if history:
        hist_text = "\n".join(f"[{t['role']}] {t['content']}" for t in history)
        ctx_lines.append(f"最近对话：\n{hist_text}")
    if has_baseline:
        ctx_lines.append("会话中存在已编译的基线查询（本轮可能是对上一问的追问）。")

    user_block = "\n\n".join([*ctx_lines, f"用户消息：{user_text}"])
    messages = [
        {"role": "system", "content": _CLASSIFY_SYSTEM},
        {"role": "user", "content": user_block},
    ]
    try:
        response = await resilient_invoke(
            messages,
            chain=chain,
            label="qa_route_classify",
            max_tokens=120,
            temperature=0.0,
        )
        payload = _extract_json((response or {}).get("content"))
        if not payload:
            raise ValueError("分类输出不含合法 JSON")
        route = str(payload.get("route") or "").strip().lower()
        if route not in {ROUTE_METRIC, ROUTE_PLAN, ROUTE_CHAT}:
            raise ValueError(f"非法 route: {route}")
        confidence = float(payload.get("confidence") or 0.0)
        return route, min(1.0, max(0.0, confidence))
    except Exception as exc:  # noqa: BLE001 —— 分类失败按数据集登记情况降级，不新增错误路径
        log.info("[qa_route] Stage2 LLM 分类失败（降级）: {}", exc)
        return (ROUTE_METRIC if dataset else ROUTE_PLAN), 0.0


# ── 主入口 ────────────────────────────────────────────────────────────────


async def route_request(session_state: RuntimeSessionState, user_text: str) -> RouteDecision:
    """每轮路由：硬规则 → 语义层登记探测 → LLM 上下文分类 → 纯代码裁决。异常 fail-open 回落 leader。"""
    decision_id = f"rt_{uuid4().hex[:8]}"
    started = time.time()
    try:
        qa_cfg = config.qa
        if not (qa_cfg.enabled and qa_cfg.route.enabled):
            decision = RouteDecision(route=ROUTE_AUTO, decision_id=decision_id, signals={"skipped": True})
            log.info("[qa_route] 路由未启用，直通 leader | decision_id={}", decision_id)
            return decision

        text = str(user_text or "").strip()

        # ── Stage 1a：chat 锚定寒暄（全匹配，0 LLM） ──
        if _looks_like_chat(text):
            decision = RouteDecision(
                route=ROUTE_CHAT,
                constraints=[CONSTRAINT_NO_DATA_TOOLS],
                signals={"hard_rules": ["chat_greeting"]},
                decision_id=decision_id,
            )
            return _log_and_return(decision, started)

        # ── Stage 1b：数据集解析 + 语义层登记探测（未登记排除 metric） ──
        dataset = session_state.current_ds
        dataset_name = dataset.full_name if dataset else ""
        readiness = ""
        if dataset:
            readiness = await _probe_readiness(dataset)
            if readiness == "L0":
                # 未登记/未采集：排除 metric，交通用 leader（自由 SQL 探索照旧）
                decision = RouteDecision(
                    route=ROUTE_PLAN,
                    readiness=readiness,
                    dataset=dataset_name,
                    constraints=[],
                    signals={"hard_rules": ["dataset_unregistered"]},
                    decision_id=decision_id,
                )
                return _log_and_return(decision, started)

        # ── Stage 1c：基线契约存在性探测（分类器上下文信号 + decision 归因） ──
        baseline = await _latest_compiled_contract(session_state.session_id)

        # ── Stage 2：LLM 单次上下文分类（metric|plan|chat） ──
        history = _recent_history(session_state)
        llm_route, confidence = await _llm_classify(
            text,
            history,
            dataset_name,
            has_baseline=bool(baseline is not None and baseline.id),
        )

        # ── Stage 3：纯代码裁决（本轮冻结） ──
        # 问数必须锁定数据集：未选择时不进 agent，直接回用户提示（语义工具亦只认 current_ds）
        if llm_route == ROUTE_METRIC and not dataset:
            decision = RouteDecision(
                route=ROUTE_USER,
                prompt="请先选择要查询的业务数据集，再发起问数请求。",
                signals={"hard_rules": ["dataset_not_selected"]},
                decision_id=decision_id,
            )
            return _log_and_return(decision, started)

        constraints: list[str] = []
        if llm_route == ROUTE_METRIC and dataset and readiness == "L0":
            # 分类与登记探测矛盾：以探测为准（未登记不进契约链路）
            llm_route = ROUTE_PLAN
        if llm_route == ROUTE_METRIC:
            constraints.extend([CONSTRAINT_INTENT_ONLY, CONSTRAINT_NO_RAW_SQL])
        if llm_route == ROUTE_CHAT:
            constraints.append(CONSTRAINT_NO_DATA_TOOLS)

        decision = RouteDecision(
            route=llm_route,
            readiness=readiness,
            dataset=dataset_name,
            constraints=constraints,
            signals={
                "hard_rules": [],
                "llm_class": llm_route,
                "confidence": confidence,
                "history_turns": len(history),
                "has_baseline": bool(baseline is not None and baseline.id),
            },
            decision_id=decision_id,
            baseline_contract_id=int(baseline.id) if baseline is not None and baseline.id else 0,
        )
        return _log_and_return(decision, started)
    except Exception as exc:  # noqa: BLE001 —— 路由器自身故障 fail-open：回落通用 leader
        log.warning("[qa_route] 路由器异常（fail-open 回落 leader）: {}", exc)
        return RouteDecision(route=ROUTE_AUTO, decision_id=decision_id, signals={"error": str(exc)[:120]})


def _log_and_return(decision: RouteDecision, started: float) -> RouteDecision:
    """路由决策留痕（route/decision_id/signals/耗时，B8 可观测底座）。"""
    decision.signals["elapsed_ms"] = round((time.time() - started) * 1000, 1)
    log.info(
        "[qa_route] {} | decision_id={} | dataset={} | constraints={} | signals={}",
        decision.route,
        decision.decision_id,
        decision.dataset,
        decision.constraints,
        decision.signals,
    )
    return decision
