"""编译用例：QueryIntent → 解析门禁 → 契约编译 → 三道闸自检 → 契约落库。

入参为入口已解析并做过完整性校验的 QueryIntent（一次解析、全链复用）；qa 总开关
与数据源非空校验在 run_query_metric 前置完成。数据源身份统一取会话数据集全名
db.schema（BizDatasetConfig.full_name），写入 query_contract.datasource；
datasource_id 仅用于语义层与权限服务的定向查询。门禁 / 编译 / 自检任一环节失败
以 QAError 结构化返回并落 rejected 留痕。
"""

from __future__ import annotations

from codegenx.ai_service.metric_query.constants import ErrorCode, QAError
from codegenx.ai_service.metric_query.contract.compiler import compile_query as render_sql
from codegenx.ai_service.metric_query.gate.audit import audit_contract
from codegenx.ai_service.metric_query.gate.context import GateContext
from codegenx.ai_service.metric_query.gate.resolve import resolve_query
from codegenx.ai_service.metric_query.intention.intent import QueryIntent
from codegenx.ai_service.metric_query.lookup import SemanticLookup, ServiceSemanticLookup
from codegenx.ai_service.metric_query.query_context import QuerySession
from codegenx.ai_service.metric_query.query_dto import CompileResult
from codegenx.ai_service.metric_query.snapshot import contract_service
from codegenx.ai_service.metric_query.verify.sanity import build_card_info
from codegenx.ai_service.semantic.datasource import datasource_service
from codegenx.ai_service.utils.config import config


def _gate_context(schema: str) -> GateContext:
    """平台配置 → 门禁上下文（上限、时区、默认口径、JOIN 跳数、新鲜度容忍）。"""
    return GateContext(
        schema=schema,
        default_limit=config.qa.default_limit,
        max_limit=config.qa.max_limit,
        timezone=config.qa.timezone,
        default_basis=config.qa.default_basis,
        default_preset=config.qa.default_preset,
        max_join_hops=config.semantic.max_join_hops,
        freshness_tolerance_days=config.qa.verify.freshness_tolerance_days,
    )


async def _card_info(lookup: SemanticLookup, metric_names: list[str]) -> dict[str, dict[str, object]]:
    """复用门禁 lookup 缓存取指标卡声明（同一批定向查询，零额外查库）。"""
    cards: dict[str, dict[str, object]] = {}
    for name in metric_names:
        matches = await lookup.match_metrics(name)
        if matches:
            cards[name] = build_card_info(matches[0])
    return cards


async def compile_query(intent: QueryIntent, sess: QuerySession) -> CompileResult:
    """把逻辑 intent 编译为查询契约并落库；门禁失败以 QAError 结构化返回。"""
    datasource = sess.current_ds or ""
    try:
        datasource_id, _ = await datasource_service.resolve_datasource(sess.db_name)
    except LookupError as exc:
        return CompileResult(ok=False, error=QAError(ErrorCode.E_INTENT_INCOMPLETE, str(exc), retryable=False))

    # 编译期取数口：门禁 / 新鲜度探针 / 三道闸白名单 / 指标卡声明全部经同一实例，
    # 内部缓存保证两遍门禁不重复查库（无全量语义快照）。
    lookup = ServiceSemanticLookup(datasource_id, datasource)

    try:
        resolution = await resolve_query(intent, lookup, _gate_context(sess.db_schema), user_id=str(sess.user_id))
        resolved = resolution.resolved
        sql, sql_params, contract = render_sql(resolved, intent)
        # 三道闸（编译后自检）：T1 权限节点覆盖 / T2 AST 安全 / T3 语义白名单
        audit_contract(
            sql,
            sql_params,
            contract,
            whitelist=await lookup.query_whitelist(),
            permission=resolution.permission_env,
        )
    except QAError as exc:
        contract_id = await contract_service.save_rejected(
            sess, datasource, datasource_id, intent.model_dump(), exc
        )
        return CompileResult(ok=False, error=exc, contract_id=contract_id, status="rejected")

    # 契约绑定编译用户：防止他人执行同一 contract_id 读到注入后的范围数据
    contract["user_id"] = str(sess.user_id or "")
    contract_id = await contract_service.save_compiled(
        sess=sess,
        datasource_id=datasource_id,
        datasource=datasource,
        intent=intent.model_dump(),
        contract=contract,
        sql=sql,
        params=sql_params,
        gate_report=resolution.report.to_list(),
    )
    metric_names = [m.name for m in resolved.metrics]
    return CompileResult(
        ok=True,
        contract_id=contract_id,
        status="compiled",
        sql=sql,
        limit=resolved.limit,
        tables=resolved.tables,
        time_range=(
            {
                "start": resolved.time.start.isoformat(),
                "end": resolved.time.end.isoformat(),
                "preset": resolved.time.preset,
            }
            if resolved.time
            else None
        ),
        gate_report=resolution.report.to_list(),
        warnings=[*resolved.notes],
        fingerprint=contract.get("fingerprint", ""),
        metrics_count=len(resolved.metrics),
        dimensions_count=len(resolved.dimensions),
        datasource=datasource,
        datasource_id=datasource_id,
        metric_names=metric_names,
        # G12/C1 列口径声明随编译一次带出，工具层不再二次加载语义层
        card_info=await _card_info(lookup, metric_names),
    )
