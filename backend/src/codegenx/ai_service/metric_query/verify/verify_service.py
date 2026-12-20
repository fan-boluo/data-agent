"""结果评估用例：对一次执行的展示行完成全部验算并产出结论标注。

一次调用覆盖 G12 数值合理性、C1 行内公式验算、C1 claim 平台复算与截断说明，
执行侧只需拿 VerificationOutcome：math_failed 决定是否打回重算，notes 直接作为
执行结果的提示语。校验对象为展示行（截断外余组不进入结论）；各项验算异常
均不阻断已执行结果（降级为跳过并留痕）。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from codegenx.ai_service.metric_query.verify.claims import (
    ClaimResult,
    build_column_aliases,
    check_derived_rows,
    verify_claims,
)
from codegenx.ai_service.metric_query.verify.sanity import SanityReport, check_numerical_sanity
from codegenx.ai_service.utils.config import config
from shared import log


@dataclass(frozen=True)
class VerificationOutcome:
    """一次结果评估的结论：各项报告 + 结论标注；math_failed 表示数学断言未通过。"""

    sanity: SanityReport | None
    derived_check: SanityReport | None
    claims: tuple[ClaimResult, ...]
    notes: tuple[str, ...]

    @property
    def math_failed(self) -> bool:
        return bool((self.sanity and self.sanity.violations) or (self.derived_check and self.derived_check.violations))


def _assertion_notes(sanity: SanityReport | None, derived_check: SanityReport | None, retried: bool) -> list[str]:
    """数学断言未过 →【结果不可信】；通过但有注记 → 原样透出（各取前 3 条）。"""
    failures: list[str] = []
    if sanity is not None:
        failures.extend(sanity.violations[:3])
    if derived_check is not None:
        failures.extend(derived_check.violations[:3])
    if failures:
        note = "【结果不可信】" + "；".join(failures)
        if retried:
            note += "（已打回重算一次仍未通过）"
        return [note]
    notes: list[str] = []
    if sanity is not None and sanity.annotations:
        notes.append("；".join(sanity.annotations[:3]))
    if derived_check is not None and derived_check.annotations:
        notes.append("；".join(derived_check.annotations[:3]))
    return notes


def _claims_notes(claims: Sequence[ClaimResult]) -> list[str]:
    """claim 复算未通过 → 逐条列明细，引用这些数字的结论不可信。"""
    mismatch = [c for c in claims if c.status == "mismatch"]
    if not mismatch:
        return []
    rendered = "；".join(
        f"{c.claim_id}({c.metric} {c.claim_type} 自报 {c.claimed:g} vs 复算 {c.computed:g})"
        f"{(': ' + c.detail) if c.detail else ''}"
        for c in mismatch[:3]
    )
    return [f"⚠️ 证据复算未通过，引用这些数字的结论不可信：{rendered}"]


def _truncation_note(display_limit: int, other_bucket: Mapping[str, Any]) -> list[str]:
    rest_count = int(other_bucket.get("group_count") or 0)
    note = f"结果超过展示上限 {display_limit}，已截断：其余 {rest_count} 组未展示"
    sums = other_bucket.get("sums")
    if isinstance(sums, Mapping) and sums:
        rendered_sums = ", ".join(f"{key}={value:g}" for key, value in list(sums.items())[:4])
        note += f"（otherBucket 聚合: {rendered_sums}）"
    return [note]


def assess_result(
    visible: Sequence[Mapping[str, Any]],
    *,
    resolved: Mapping[str, Any],
    has_compare: bool,
    ratio_columns: Sequence[str],
    count_columns: Sequence[str],
    claims: Sequence[object],
    additive_map: Mapping[str, bool] | None,
    truncated: bool,
    other_bucket: Mapping[str, Any],
    display_limit: int,
    retried: bool = False,
) -> VerificationOutcome:
    """对展示行执行全部验算并拼装结论标注；verify 总开关关闭时只保留截断说明。"""
    verify_cfg = config.qa.verify
    if not verify_cfg.enabled:
        truncated_notes = _truncation_note(display_limit, other_bucket) if truncated else []
        return VerificationOutcome(None, None, (), tuple(truncated_notes))

    derived_specs = [m for m in (resolved.get("metrics") or []) if isinstance(m, Mapping)]
    sanity: SanityReport | None = None
    derived_check: SanityReport | None = None
    try:
        sanity = check_numerical_sanity(
            visible,
            ratio_columns=ratio_columns,
            count_columns=count_columns,
            small_sample_rows=verify_cfg.small_sample_rows if ratio_columns or count_columns or has_compare else 0,
            volatility_ratio=verify_cfg.volatility_ratio if has_compare else 0.0,
        )
    except Exception as exc:  # noqa: BLE001 - 数值校验异常不阻断已执行结果
        log.warning("metric-query numerical sanity failed (ignored): {}", exc)
    try:
        derived_check = check_derived_rows(visible, derived_specs)
    except Exception as exc:  # noqa: BLE001 - 行内验算异常不阻断已执行结果
        log.warning("metric-query derived assertion failed (ignored): {}", exc)

    # C1 claim 平台复算：模型自报数值用最终结果集重算核对，不认载荷中的自报 verified
    claim_results: list[ClaimResult] = []
    if claims:
        try:
            claim_results = verify_claims(
                visible,
                claims,
                aliases=build_column_aliases(resolved),
                additive_map=additive_map if isinstance(additive_map, Mapping) else {},
                truncated=truncated,
            )
        except Exception as exc:  # noqa: BLE001 - claim 复算异常不阻断已执行结果
            log.warning("metric-query claims verification failed (ignored): {}", exc)

    notes = [*_assertion_notes(sanity, derived_check, retried), *_claims_notes(claim_results)]
    if truncated:
        notes.extend(_truncation_note(display_limit, other_bucket))
    return VerificationOutcome(sanity, derived_check, tuple(claim_results), tuple(notes))
