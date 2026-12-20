"""执行用例：加载已编译契约 → 执行前复核 → 三道闸 → 运行 SQL → 截断 → 验算 → 快照。

执行前复核（任一不过即拒绝执行）：
  1. 契约可执行：存在、状态 compiled、含 SQL、内容指纹一致（防落库后被篡改）；
  2. 数据源一致：契约数据集须与当前会话数据集一致，禁止跨数据集执行；
  3. 语义未失效：指标定义版本变更即拒绝旧契约（《语义层设计》§6）；
  4. 权限未失效：契约绑定用户 + 权限版本（含范围/角色/列策略）变更即失效，
     旧契约未携带权限环境同样拒绝（无谓词 = 全量可见）；
  5. 三道闸 T1/T2/T3 复核契约产物（防编译器缺陷产物漏网）。

失败统一以 ExecuteResult.error（QAError）结构化返回，message 为其可读形态。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from codegenx.ai_service.metric_query.constants import ErrorCode, QAError
from codegenx.ai_service.metric_query.execute.runner import result_fingerprint, run_contract_sql
from codegenx.ai_service.metric_query.gate.audit import audit_contract
from codegenx.ai_service.metric_query.gate.resolve import resolve_permission_env
from codegenx.ai_service.metric_query.lookup import ServiceSemanticLookup
from codegenx.ai_service.metric_query.query_context import QuerySession
from codegenx.ai_service.metric_query.query_dto import ExecuteResult
from codegenx.ai_service.metric_query.snapshot import contract_service
from codegenx.ai_service.metric_query.snapshot.contract_record import ContractRecord
from codegenx.ai_service.metric_query.verify import assess_result, split_truncated
from codegenx.ai_service.metric_query.verify.sanity import TruncationReport
from codegenx.ai_service.metric_query.verify.staleness import (
    contract_fingerprint,
    permission_version_stale,
    semantic_bindings_stale,
)
from codegenx.ai_service.semantic import metric_service
from shared import log


def _failure(code: ErrorCode, message: str, *, hint: str = "") -> ExecuteResult:
    error = QAError(code, message, hint=hint, retryable=False)
    return ExecuteResult(ok=False, message=f"{code.value}: {message}", error=error)


def _qa_error_failure(exc: QAError) -> ExecuteResult:
    return ExecuteResult(ok=False, message=f"{exc.code.value}: {exc.message}", error=exc)


def _resolved_part(contract: Mapping[str, Any]) -> dict[str, Any]:
    resolved = contract.get("resolved")
    return resolved if isinstance(resolved, dict) else {}


async def _load_compiled(contract_id: int | str) -> ContractRecord | ExecuteResult:
    """契约可执行性复核：id 合法、存在、状态 compiled、含 SQL、内容指纹一致。"""
    raw_id = str(contract_id or "").strip()
    if not raw_id.isdigit():
        return _failure(ErrorCode.E_INTENT_INCOMPLETE, "contract_id 非法", hint="请使用编译结果返回的契约 id")
    contract_id_int = int(raw_id)
    row = await contract_service.load_contract(contract_id_int)
    if row is None:
        return _failure(ErrorCode.E_INTENT_INCOMPLETE, f"契约不存在: {raw_id}")
    if row.status != "compiled":
        suffix = f"（{row.error_code}）" if row.error_code else ""
        return _failure(ErrorCode.E_SEMANTIC_STALE, f"契约状态为 {row.status}{suffix}，不可执行")
    if not str(row.resolved_sql or "").strip():
        return _failure(ErrorCode.E_SEMANTIC_STALE, "契约缺少 SQL，不可执行")
    stored_fingerprint = str(row.contract_json.get("fingerprint") or "")
    if stored_fingerprint and contract_fingerprint(row.contract_json) != stored_fingerprint:
        return _failure(ErrorCode.E_SEMANTIC_STALE, "契约内容校验失败（指纹不一致），契约可能被篡改，须重新编译")
    return row


def _check_datasource(row: ContractRecord, sess: QuerySession) -> ExecuteResult | None:
    """契约数据源为会话数据集全名 db.schema；执行连接取库名部分，并禁止跨数据集执行。"""
    db_name = str(row.datasource or "").strip().partition(".")[0]
    if not db_name:
        return _failure(ErrorCode.E_SEMANTIC_STALE, "契约缺少数据源信息，不可执行")
    if sess.db_name and sess.db_name != db_name:
        return _failure(
            ErrorCode.E_SEMANTIC_STALE,
            f"契约数据源（{row.datasource}）与当前数据集（{sess.current_ds}）不一致，禁止跨数据集执行",
        )
    return None


async def _check_semantic_fresh(contract: Mapping[str, Any], datasource_id: int) -> ExecuteResult | None:
    """执行前语义版本校验：指标定义变更即拒绝旧契约；定向加载绑定，不拉全量语义快照。"""
    if not datasource_id:
        return None
    try:
        current_bindings = await metric_service.load_bindings(datasource_id)
    except Exception as exc:  # noqa: BLE001 - 版本绑定读取失败按无变更处理（T3 白名单兜底）
        log.warning("metric-query binding lookup failed (ignored): {}", exc)
        current_bindings = {}
    stale = semantic_bindings_stale(contract, current_bindings)
    if stale:
        return _failure(ErrorCode.E_SEMANTIC_STALE, f"指标定义已变更，契约须重编译: {', '.join(stale)}")
    return None


async def _check_permission_fresh(
    contract: Mapping[str, Any],
    *,
    contract_id: int,
    datasource_id: int,
    sess: QuerySession,
) -> Any:
    """执行前权限复核，返回当前权限环境；契约绑定用户 / 权限版本变更即拒绝。"""
    contract_user = str(contract.get("user_id") or "")
    current_user = str(sess.user_id or "")
    if contract_user and contract_user != current_user:
        raise QAError(
            ErrorCode.E_PERMISSION_DENIED,
            f"契约 #{contract_id} 属于其他用户，禁止跨用户执行",
            retryable=False,
        )
    if not datasource_id:
        return None
    current_perm = await resolve_permission_env(
        user_id=current_user,
        datasource_id=datasource_id,
        tables=list(_resolved_part(contract).get("tables") or []),
        stage="execute",
    )
    if permission_version_stale(contract, current_perm.permission_version):
        raise QAError(ErrorCode.E_SEMANTIC_STALE, "权限版本已变更，契约须重编译", retryable=False)
    # 旧契约没有权限环境字段：即使解析成功也不能放行（无谓词 = 全量可见）
    if current_perm.needed and "permission_version" not in contract:
        raise QAError(ErrorCode.E_SEMANTIC_STALE, "旧契约未携带权限环境，须重新编译", retryable=False)
    return current_perm


async def _load_whitelist(datasource_id: int, db_name: str) -> Any:
    """三道闸 T3 白名单：定向加载的轻量快照；加载失败显式降级留痕。"""
    if not datasource_id:
        return None
    try:
        return await ServiceSemanticLookup(datasource_id, db_name).query_whitelist()
    except Exception as exc:  # noqa: BLE001 - 白名单加载失败 T3 显式降级留痕
        log.warning("metric-query whitelist load failed (T3 degraded): {}", exc)
        return None


async def _run_once(
    sql: str,
    sql_params: list[Any],
    db_name: str,
    schema: str,
    *,
    display_limit: int,
    aggregate: bool,
) -> tuple[list[dict[str, Any]], TruncationReport, str, int] | ExecuteResult:
    """单次执行 + 截断切分：返回 (展示行, 截断报告, 结果指纹, 取回行数)。"""
    try:
        rows = await run_contract_sql(sql, sql_params, db_name, schema)
    except ValueError as exc:
        return _failure(ErrorCode.E_UNSAFE_SQL, str(exc))
    if display_limit > 0:
        truncation = split_truncated(rows, display_limit, aggregate=aggregate)
    else:
        # 旧契约未携带 resolved.limit：跳过切分（向后兼容），全量返回
        truncation = TruncationReport(visible=[dict(r) for r in rows], truncated=False, total_groups=len(rows))
    return truncation.visible, truncation, result_fingerprint(rows), len(rows)


async def execute_query(
    contract_id: int | str,
    sess: QuerySession,
    *,
    claims: list[Any] | None = None,
    ratio_columns: list[str] | None = None,
    count_columns: list[str] | None = None,
    additive_map: Mapping[str, bool] | None = None,
) -> ExecuteResult:
    """执行已落库契约：复核 → 运行 SQL → 截断 → 验算 → 落快照。

    入参确定性化：契约 id / 会话 / 校验列口径（G12/C1）/ 断言清单均为显式参数。
    C1 失败打回重算一次：数学断言未过时重执行一次，仍失败则照常返回数据并标注
    【结果不可信】（数据可用性优先，结论打标）。
    """
    loaded = await _load_compiled(contract_id)
    if isinstance(loaded, ExecuteResult):
        return loaded
    row = loaded
    contract = row.contract_json
    contract_id_int = row.id
    sql = str(row.resolved_sql or "").strip()
    sql_params = list(row.params or [])

    if (failure := _check_datasource(row, sess)) is not None:
        return failure
    db_name = str(row.datasource or "").partition(".")[0]
    datasource_id = int(row.datasource_id or 0)
    if (failure := await _check_semantic_fresh(contract, datasource_id)) is not None:
        return failure
    try:
        current_perm = await _check_permission_fresh(
            contract, contract_id=contract_id_int, datasource_id=datasource_id, sess=sess
        )
    except QAError as exc:
        return _qa_error_failure(exc)
    try:
        audit_contract(
            sql,
            sql_params,
            contract,
            whitelist=await _load_whitelist(datasource_id, db_name),
            permission=current_perm,
        )
    except QAError as exc:
        return _qa_error_failure(exc)

    resolved = _resolved_part(contract)
    schema = str(contract.get("schema") or "").strip()
    try:
        display_limit = int(resolved.get("limit") or 0)
    except (TypeError, ValueError):
        display_limit = 0
    has_compare = bool(resolved.get("compare")) or bool(
        isinstance(contract.get("intent"), Mapping) and contract["intent"].get("compare")
    )
    ratio_cols = [str(c) for c in (ratio_columns or []) if c]
    count_cols = [str(c) for c in (count_columns or []) if c]
    raw_claims = claims if isinstance(claims, list) else []

    retried = False
    while True:
        attempt = await _run_once(
            sql, sql_params, db_name, schema, display_limit=display_limit, aggregate=bool(resolved.get("metrics"))
        )
        if isinstance(attempt, ExecuteResult):
            return attempt
        visible, truncation, fingerprint, full_row_count = attempt
        verification = assess_result(
            visible,
            resolved=resolved,
            has_compare=has_compare,
            ratio_columns=ratio_cols,
            count_columns=count_cols,
            claims=raw_claims,
            additive_map=additive_map,
            truncated=truncation.truncated,
            other_bucket=truncation.other_bucket,
            display_limit=display_limit,
            retried=retried,
        )
        if not verification.math_failed or retried:
            break
        retried = True
        log.warning("metric-query math assertion failed, retrying once")

    # 落快照 + 回写契约指纹：异常不影响结果返回（已查到的数据仍可用）；
    # 快照记录执行事实（全量取回行数），展示切分不改变客观事实
    try:
        await contract_service.save_execution(
            contract_id=contract_id_int,
            turn_id=sess.request_id,
            row_count=full_row_count,
            result_fingerprint=fingerprint,
        )
    except Exception as exc:  # noqa: BLE001 - 快照落库失败不阻断已执行结果
        log.warning("metric-query snapshot persist failed (ignored): {}", exc)

    return ExecuteResult(
        ok=True,
        message="；".join(verification.notes),
        rows=visible,
        row_count=len(visible),
        fingerprint=fingerprint,
        contract_fingerprint=str(contract.get("fingerprint") or ""),
        contract_id=contract_id_int,
        sanity=verification.sanity,
        truncated=truncation.truncated,
        other_bucket=truncation.other_bucket,
        total_groups=truncation.total_groups,
        full_row_count=full_row_count,
        derived_check=verification.derived_check,
        claims=[c.to_dict() for c in verification.claims],
        retried=retried,
    )
