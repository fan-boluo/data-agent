"""报告证据绑定用例（C1）：按 contractId 重执行契约并用平台复算 claims。

平台复算 = 重新执行契约 SQL 取全量行，用 verify_claims 重算每条断言；结论只认
平台重算结果，模型自报的 verified/passed 一律忽略。任一断言 mismatch / 契约不可
执行即整体不通过（返回明细，由工具层打回）。

fail-closed 校验：契约不存在 / 非 compiled / 跨用户 / 指纹不一致 → 不通过。
当前主链路未接线（无工具调用方），作为 C1 报告证据绑定的入口保留。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from codegenx.ai_service.metric_query.execute.runner import run_contract_sql
from codegenx.ai_service.metric_query.snapshot import contract_service
from codegenx.ai_service.metric_query.verify.claims import build_column_aliases, verify_claims
from codegenx.ai_service.metric_query.verify.staleness import contract_fingerprint
from codegenx.ai_service.semantic import metric_service
from shared import log

MAX_EVIDENCE_ITEMS = 5  # 单次报告最多绑定的契约数
MAX_EVIDENCE_CLAIMS = 20  # 单次报告最多复算的断言数


def _entry(raw_id: str, detail: str, *, ok: bool = False, claims: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"contract_id": raw_id, "ok": ok, "claims": claims or [], "detail": detail}


async def verify_evidence(user_id: str, items: list[Any]) -> list[dict[str, Any]]:
    """按 contractId 重执行契约并复算 claims；逐项返回 {contract_id, ok, claims, detail}。"""
    results: list[dict[str, Any]] = []
    total_claims = 0
    for item in items[:MAX_EVIDENCE_ITEMS]:
        entry = item if isinstance(item, Mapping) else {}
        raw_id = str(entry.get("contractId") or "").strip()
        raw_claims = entry.get("claims")
        claims: list[Any] = raw_claims if isinstance(raw_claims, list) else []

        row = await contract_service.load_contract(int(raw_id)) if raw_id.isdigit() else None
        if row is None:
            results.append(_entry(raw_id, f"契约不存在: {raw_id}"))
            continue
        if row.status != "compiled":
            results.append(_entry(raw_id, f"契约状态 {row.status}，不可复算"))
            continue
        contract = row.contract_json
        if str(contract.get("user_id") or "") != str(user_id or ""):
            results.append(_entry(raw_id, "契约属于其他用户，禁止作为证据复算"))
            continue
        stored_fp = str(contract.get("fingerprint") or "")
        if stored_fp and contract_fingerprint(contract) != stored_fp:
            results.append(_entry(raw_id, "契约指纹校验失败，须重新编译"))
            continue
        if total_claims + len(claims) > MAX_EVIDENCE_CLAIMS:
            results.append(_entry(raw_id, f"断言总数超过上限 {MAX_EVIDENCE_CLAIMS}"))
            continue

        sql = str(row.resolved_sql or "").strip()
        sql_params = list(row.params or [])
        db_name = str(row.datasource or "").strip().partition(".")[0]
        resolved = contract.get("resolved") if isinstance(contract, Mapping) else {}
        resolved = resolved if isinstance(resolved, Mapping) else {}
        schema = str(contract.get("schema") or "").strip()
        if not sql or not db_name:
            results.append(_entry(raw_id, "契约缺少 SQL/数据源，不可复算"))
            continue
        try:
            rows = await run_contract_sql(sql, sql_params, db_name, schema)
        except ValueError as exc:
            results.append(_entry(raw_id, f"契约重执行失败: {exc}"))
            continue

        # additive 登记从当前语义层读取（不可加指标的加总类断言按登记跳过）：定向加载指标卡
        additive_map: dict[str, bool] = {}
        datasource_id = int(row.datasource_id or 0)
        if datasource_id:
            try:
                cards = await metric_service.load_cards(datasource_id)
                additive_map = {card.name: bool(getattr(card, "is_additive", True)) for card in cards}
            except Exception as exc:  # noqa: BLE001 - additive 登记读取失败按可加处理（少跳过，不阻断）
                log.warning("metric-query evidence additive lookup failed (ignored): {}", exc)

        total_claims += len(claims)
        claim_results = verify_claims(rows, claims, aliases=build_column_aliases(resolved), additive_map=additive_map)
        ok = bool(claim_results) and all(c.status == "verified" for c in claim_results)
        results.append(
            _entry(
                raw_id,
                ""
                if ok
                else "；".join(
                    f"{c.claim_id} {c.status}{(': ' + c.detail) if c.detail else ''}"
                    for c in claim_results
                    if c.status != "verified"
                ),
                ok=ok,
                claims=[c.to_dict() for c in claim_results],
            )
        )
    return results
