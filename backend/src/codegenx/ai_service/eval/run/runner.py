"""评测执行器：API 入队 → 单 worker 串行消费（逐题重放 → 评分 → 汇总）。

重放通道：
  - InProcessReplay —— runner 默认：进程内直调 chat_service.stream_message，零 HTTP 开销；
  - HttpReplay —— CLI 独立脚本用：跨进程 httpx 调 /ai/internal/chat/gen（本模块的
    build_payload / prepare_eval_request 与内部端点共用同一套请求约定）。

本模块只负责服务端编排：任务队列消费、内部重放、等 trace 落库、进度回写、指标汇总。
单 worker 串行（评测会打满 LLM 配额）；任务落库排队（pending → queued → running），
服务重启后自动恢复遗留 pending 任务；运行中取消为协作式（题目间隙检查）。
"""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx

from codegenx.ai_service.eval import constants as eval_constants
from codegenx.ai_service.eval.case import service as case_service
from codegenx.ai_service.eval.dataset import service as dataset_service
from codegenx.ai_service.eval.review import service as review_service
from codegenx.ai_service.eval.run import aggregate
from codegenx.ai_service.eval.run import repository as run_repo
from codegenx.ai_service.eval.score import service as score_service
from codegenx.ai_service.schema.ai_schema import UserAIRequest
from codegenx.ai_service.system_app import get_app
from codegenx.ai_service.trace import spans as trace_service
from codegenx.ai_service.utils.config import config
from db.postgres import dataset_catalog
from db.postgres.tables import telemetry as m
from shared import log
from shared.config.config import get_settings
from shared.constants import EVAL_TENANT_USER_ID

EVAL_PREFIX = "eval"  # 重放 trace_id 前缀：eval-{case_id}-{随机}，score 据此关联
INTERNAL_PATH = "/ai/internal/chat/gen"  # 内部重放端点（挂在 app_base_path=/api 下）

# 评测提交制提示词（与 internal_router 里一致，挪出来让两条路径共用）
_EVAL_SUBMIT_DIRECTIVE = (
    "\n\n【评测模式要求】本题最终答案必须通过 submit_answer 工具提交，评测只以提交内容为准：\n"
    "1. SQL 题：调用 submit_answer 并传 sql 参数，值为最终答案 SQL（单条完整可执行）；\n"
    "2. 文本题：调用 submit_answer 并传 answer 参数，值为最终回答文本；\n"
    "3. 未通过 submit_answer 提交的作答一律判错。分析过程可以自由使用其他工具，"
    "但完成后必须调用 submit_answer 收尾。"
)

_worker: asyncio.Task | None = None


# ============================================================= 重放 payload / 策略


def internal_headers(token: str) -> dict[str, str]:
    """内部端点请求头（服务间静态凭证，替代用户 JWT 登录）。"""
    return {"X-Internal-Token": token}


def build_payload(case: dict[str, Any], app_id: str, client_version: str = "eval-service") -> dict[str, Any]:
    """构造 chat 请求（trace/session 编码 case，便于评分与回放关联）。"""
    trace_id = case["trace_id"]
    payload: dict[str, Any] = {
        "appId": app_id,
        "message": case["question"],
        "userId": EVAL_TENANT_USER_ID,
        "sessionId": f"evalsess-{trace_id}",
        "traceId": trace_id,
        "requestId": f"evalreq-{trace_id}",
        "clientVersion": client_version,
    }
    db_name = case.get("db_name") or ""
    if db_name:
        payload["dbName"] = db_name
        # currentDb 需是白名单中完整的 datasource.schema 值；db_name 已是完整值直接用，否则反查
        current_db = db_name if db_name in dataset_catalog.PUBLIC_SCHEMAS else None
        if not current_db:
            ds, sch = dataset_catalog.db_name(db_name), dataset_catalog.schema_name(db_name)
            current_db = f"{ds}.{sch}" if ds and sch else None
        if current_db:
            payload["currentDb"] = current_db
    return payload


def prepare_eval_request(request: UserAIRequest) -> None:
    """评测专用的请求兜底（进程内直调与 HTTP 端点共用）。

    1. userId 兜底评测租户；2. 注入数据源白名单；3. 追加提交制提示词；
    4. 越界 currentDb 置空（agent 会反问选择）。直接 mutate 入参。
    """
    if not str(request.user_id or "").strip():
        request.user_id = "0"
    request.available_schemas = list(dataset_catalog.PUBLIC_SCHEMAS)
    request.message = request.message + _EVAL_SUBMIT_DIRECTIVE
    if request.current_db and request.current_db not in dataset_catalog.PUBLIC_SCHEMAS:
        request.current_db = None


def payload_to_request(payload: dict[str, Any]) -> UserAIRequest:
    """build_payload 的 dict → UserAIRequest（驼峰别名由 CamelBaseModel 自动处理）。"""
    return UserAIRequest(**payload)


class ReplayStrategy(Protocol):
    """重放策略协议：execute 接收 build_payload 的 payload，返回错误文本（成功=None）。"""

    async def execute(self, payload: dict[str, Any]) -> str | None: ...


class InProcessReplay:
    """进程内直调 chat_service.stream_message（runner 默认，零 HTTP 开销）。"""

    async def execute(self, payload: dict[str, Any]) -> str | None:
        request = payload_to_request(payload)
        prepare_eval_request(request)
        try:
            stream = get_app().chat_service.stream_message(request)
            async for _ in stream:
                pass  # 消费到流结束即 turn 完成
        except Exception as exc:  # noqa: BLE001 - 重放失败转错误文本给 runner 落库
            return f"{type(exc).__name__}: {str(exc)[:200]}"
        return None


class HttpReplay:
    """跨进程 HTTP 调用（CLI / 测试可显式构造；需后端已启动）。"""

    def __init__(self, client: httpx.AsyncClient, headers: dict[str, str]) -> None:
        self._client = client
        self._headers = headers

    async def execute(self, payload: dict[str, Any]) -> str | None:
        async with self._client.stream("POST", INTERNAL_PATH, json=payload, headers=self._headers) as resp:
            if resp.status_code != 200:
                body = (await resp.aread())[:200].decode("utf-8", "replace")
                return f"HTTP {resp.status_code}: {body}"
            async for _ in resp.aiter_text():
                pass
        return None


# 默认策略：后端进程内 runner 用 InProcessReplay；CLI 跨进程需显式构造 HttpReplay
DEFAULT_STRATEGY: ReplayStrategy = InProcessReplay()


async def wait_trace(trace_id: str) -> bool:
    """轮询等 turn_end 落库（trace 异步 flush，落库后才可评分）。"""
    deadline = time.time() + float(config.eval_config.trace_wait_seconds)
    while time.time() < deadline:
        if await trace_service.trace_exists(trace_id):
            return True
        await asyncio.sleep(0.5)
    return False


# ============================================================= worker


def ensure_worker() -> None:
    """确保队列 worker 在跑（懒启动/重启恢复，幂等）。"""
    global _worker
    if _worker is None or _worker.done():
        _worker = asyncio.create_task(_worker_loop())


async def _worker_loop() -> None:
    """任务队列消费循环：按创建序领取 pending run，单 worker 串行执行。"""
    poll = max(float(config.eval_config.queue_poll_seconds), 0.5)
    while True:
        try:
            run = await run_repo.next_pending_run()
            if run is None:
                await asyncio.sleep(poll)
                continue
            await _execute(run.id)
        except asyncio.CancelledError:
            raise  # 服务停机
        except Exception as exc:  # noqa: BLE001 - worker 常驻，异常不退出循环
            log.error("eval worker 异常: {}", exc)
            await asyncio.sleep(poll)


async def _load_cases(run: m.EvalRun) -> list[m.EvalCase] | list[m.EvalCaseVersion]:
    """取本轮待评题目：绑定版本读快照（可复现），否则读当前草稿题集。"""
    if run.dataset_version_id:
        return await dataset_service.list_version_cases(run.dataset_version_id, run.limit_count)
    return await case_service.list_verified_cases(run.dataset_id, run.limit_count)


def _case_dict(case: m.EvalCase | m.EvalCaseVersion) -> dict[str, Any]:
    """题面实体 → 重放/评分所需字段（版本快照行以 case_id 为原题 id）。"""
    return {
        "id": getattr(case, "case_id", case.id),
        "question": case.question,
        "db_name": case.db_name,
        "answer_type": case.answer_type,
        "sql_query": case.sql_query,
        "sql_compare": case.sql_compare,
        "expected_result": case.expected_result,
        "text_config": case.text_config,
        "tables_used": case.tables_used,
        "efficiency": case.efficiency,
    }


async def _execute(run_id: int, strategy: ReplayStrategy = DEFAULT_STRATEGY) -> None:
    """run 主流程：取题 → 逐题重放+评分 → 汇总指标与报告。

    strategy 默认为 InProcessReplay（进程内直调），测试或 CLI 场景可传入 HttpReplay。
    """
    cfg = config.eval_config
    run = await run_repo.get_run(run_id)
    if run is None:
        log.warning("eval run 不存在: {}", run_id)
        return
    if run.status == eval_constants.RUN_STATUS_CANCELLED:  # 排队期已被取消
        return
    settings = get_settings()
    try:
        cases = [_case_dict(case) for case in await _load_cases(run)]
        await run_repo.start_run(run_id, len(cases))
        await run_repo.ensure_items(run_id, [c["id"] for c in cases])
        log.info("eval run {} 启动（策略={}），共 {} 题", run_id, type(strategy).__name__, len(cases))
        # HttpReplay 需要 httpx client；InProcessReplay 不需要（零 HTTP 开销）
        http_client: httpx.AsyncClient | None = None
        if isinstance(strategy, HttpReplay):
            base_url = cfg.base_url or f"http://127.0.0.1:{settings.app_port}"
            http_client = httpx.AsyncClient(base_url=base_url, timeout=cfg.timeout_seconds, trust_env=False)
        try:
            for case in cases:
                # 协作式取消：题目间隙检查标志，已完成题保留，余下题不再执行
                if await run_repo.is_cancel_requested(run_id):
                    await run_repo.update_run(
                        run_id, status=eval_constants.RUN_STATUS_CANCELLED, ended_at=datetime.now(UTC)
                    )
                    log.info("eval run {} 已取消，剩余题目不再执行", run_id)
                    return
                await _run_case(run_id, case, strategy)
                if cfg.interval_seconds:
                    await asyncio.sleep(cfg.interval_seconds)
        finally:
            if http_client is not None:
                await http_client.aclose()
        items = aggregate.item_rows(await run_repo.list_items(run_id, limit=10_000))
        reviews = [r.model_dump() for r in await review_service.list_run_reviews(run_id)]
        metrics = aggregate.aggregate(items, reviews)
        run = await run_repo.get_run(run_id) or run
        run_row = aggregate.run_row(run)
        run_row["status"] = eval_constants.RUN_STATUS_COMPLETED  # 报告按完成态渲染
        await run_repo.update_run(
            run_id,
            status=eval_constants.RUN_STATUS_COMPLETED,
            metrics=metrics,
            report_md=aggregate.render_report(run_row, items, metrics, reviews),
            ended_at=datetime.now(UTC),
        )
        log.info("eval run {} 完成: EX={}", run_id, metrics.get("ex"))
    except Exception as exc:  # noqa: BLE001 - run 级失败落库，前端可查原因
        log.error("eval run {} 异常终止: {}", run_id, exc)
        try:
            await run_repo.update_run(
                run_id, status=eval_constants.RUN_STATUS_FAILED, error=str(exc)[:2000], ended_at=datetime.now(UTC)
            )
        except Exception as set_exc:  # noqa: BLE001 - 状态落库失败只记日志
            log.error("eval run {} 失败状态落库失败: {}", run_id, set_exc)


async def _run_case(run_id: int, case: dict, strategy: ReplayStrategy) -> None:
    """单题：重放 → 等 trace → 评分 → 写回逐题结果；失败只影响本题。"""
    trace_id = f"{EVAL_PREFIX}-{case['id']}-{uuid.uuid4().hex[:8]}"
    await run_repo.mark_item_running(run_id, case["id"], trace_id)
    started = time.perf_counter()
    try:
        payload = build_payload({**case, "trace_id": trace_id}, config.eval_config.app_id)
        error = await strategy.execute(payload)
        if error:
            raise RuntimeError(error)
        if not await wait_trace(trace_id):
            raise RuntimeError("trace 未落库（重放超时）")
        result = await score_service.score_case(trace_id, case)
        await score_service.write_scores(trace_id, case["id"], result)
        stats = await trace_service.get_trace_stats(trace_id)
        await run_repo.save_item_result(
            run_id,
            case["id"],
            status=eval_constants.ITEM_DONE,
            ex=result.ex,
            valid_sql=result.valid,
            error_type=result.error_type,
            detail=(result.detail or "")[:1000],
            efficiency=result.efficiency,
            table_recall=result.table_recall,
            steps=stats.steps,
            tool_calls=stats.tool_calls,
            tool_failures=stats.tool_failures,
            context_usage=stats.context_usage,
            duration_ms=stats.duration_ms,
        )
        await run_repo.bump_progress(run_id, done=1)
        tag = result.error_type or ("PASS" if result.ex >= 0.5 else "-")
        log.info("eval case {} {} EX={} {:.1f}s", case["id"], tag, result.ex, time.perf_counter() - started)
    except Exception as exc:  # noqa: BLE001 - 单题失败不中断整轮
        log.error("eval case {} 失败: {}", case["id"], exc)
        await run_repo.mark_item_failed(
            run_id, case["id"], str(exc)[:1000], round((time.perf_counter() - started) * 1000, 1)
        )
        await run_repo.bump_progress(run_id, failed=1)
