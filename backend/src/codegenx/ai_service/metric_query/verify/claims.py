"""C1 平台复算（纯函数）：行内公式验算 + 模型自报数值断言复算。

结论只认平台重算结果：模型自报的 verified/passed 一律忽略。
- check_derived_rows：按契约持久化的公式树重算派生列，与 SQL 产物比对；
- verify_claims：total / share / delta / growth 四类断言用结果集重算核对；
- build_column_aliases：逻辑名 → 结果列别名（m{i}/d{i}）映射，执行与证据复算共用。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from codegenx.ai_service.metric_query.verify.sanity import (
    ABS_TOLERANCE,
    REL_TOLERANCE,
    SanityReport,
    number,
    within_tolerance,
)


def _eval_formula(tree: Mapping[str, Any], row: Mapping[str, Any], name_to_idx: Mapping[str, int]) -> float | None:
    """按公式树复算单行派生值（纯函数）；叶子缺失/分母为零返回 None。

    叶子值取结果行中该叶子指标的输出列（m{j}）；DIVIDE 分母复现 SQL 侧
    NULLIF 语义（0 → None），与编译器产物对齐。
    """

    def side(operand: Any) -> float | None:
        if isinstance(operand, Mapping) and "op" in operand:
            return _eval_formula(operand, row, name_to_idx)
        name = str((operand or {}).get("metric") or "") if isinstance(operand, Mapping) else ""
        idx = name_to_idx.get(name)
        if idx is None:
            return None
        return number(row.get(f"m{idx}"))

    left = side(tree.get("left"))
    right = side(tree.get("right"))
    if left is None or right is None:
        return None
    op = str(tree.get("op") or "").strip().upper()
    if op == "ADD":
        return left + right
    if op == "SUBTRACT":
        return left - right
    if op == "MULTIPLY":
        return left * right
    if op == "DIVIDE":
        return None if abs(right) < 1e-12 else left / right
    return None


def check_derived_rows(
    rows: Sequence[Mapping[str, Any]],
    metric_specs: Sequence[Mapping[str, Any]],
    *,
    abs_tol: float = ABS_TOLERANCE,
    rel_tol: float = REL_TOLERANCE,
) -> SanityReport:
    """C1 数学断言·行内验算（纯函数）：按契约持久化的公式树重算派生列。

    对每个派生指标（resolved.metrics[i].formula，输出别名 m{i}），用结果行中
    叶子指标列（m{j}）按公式复算，与 SQL 产物比对。可加性/四则自洽由公式树
    结构保证，此处验证「编译渲染 + SQL 执行」与「Python 复算」一致。

    - 容差取宽（绝对 1e-6 / 相对 0.5% 任一满足）；
    - 公式叶子未出现在结果集（只查派生指标本身时）→ 降级为注记，不误报；
    - 旧契约未携带 formula → 跳过（向后兼容）；
    - 分母为零的行：SQL 产 NULL，复算同为 None，天然一致，跳过。
    """
    specs = [m for m in metric_specs if isinstance(m, Mapping)]
    name_to_idx: dict[str, int] = {}
    for idx, spec in enumerate(specs):
        name = str(spec.get("name") or "")
        if name and name not in name_to_idx:
            name_to_idx[name] = idx
    violations: list[str] = []
    annotations: list[str] = []
    for idx, spec in enumerate(specs):
        if not spec.get("is_derived"):
            continue
        tree = spec.get("formula")
        if not isinstance(tree, Mapping):
            continue  # 旧契约未持久化公式树，无法行内验算
        alias = f"m{idx}"
        checked = False
        for row_index, row in enumerate(rows):
            recomputed = _eval_formula(tree, row, name_to_idx)
            if recomputed is None:
                continue  # 叶子缺失或分母零：本行无法复算
            value = number(row.get(alias))
            if value is None:
                violations.append(f"第 {row_index + 1} 行派生列 {alias} 为空，但按公式可复算出 {recomputed:g}")
                break
            if not within_tolerance(value, recomputed, abs_tol=abs_tol, rel_tol=rel_tol):
                violations.append(f"第 {row_index + 1} 行派生列 {alias}={value:g} 与公式复算值 {recomputed:g} 不符")
                break
            checked = True
        if not checked and not any(alias in v for v in violations):
            annotations.append(f"派生指标 {spec.get('name')}（{alias}）公式叶子未在结果集中，跳过行内验算")
    return SanityReport(violations=tuple(violations), annotations=tuple(annotations))


@dataclass(frozen=True)
class ClaimResult:
    """单个数值断言的平台复算结论：status ∈ verified / mismatch / skipped。

    「不认模型自报 verified」：status 仅由平台重算得出，载荷中任何自报
    校验字段一律忽略。
    """

    claim_id: str
    metric: str
    claim_type: str
    status: str
    claimed: float | None = None
    computed: float | None = None
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.claim_id,
            "metric": self.metric,
            "type": self.claim_type,
            "status": self.status,
            "claimed": self.claimed,
            "computed": self.computed,
            "detail": self.detail,
        }


CLAIM_TYPES = frozenset({"total", "share", "delta", "growth"})
_PERIOD_COLUMN = "period"


def _resolve_alias(name: str, aliases: Mapping[str, str]) -> str:
    """claim 引用名 → 结果列别名：已是 m{i}/d{i} 形式直接用，否则查逻辑名映射。"""
    text = str(name or "").strip()
    if not text:
        return ""
    if len(text) > 1 and text[0] in "mdf" and text[1:].isdigit():
        return text
    return aliases.get(text, "")


def _rows_sum(rows: Sequence[Mapping[str, Any]], alias: str, predicate=None) -> float | None:
    total = 0.0
    has_value = False
    for row in rows:
        if predicate is not None and not predicate(row):
            continue
        value = number(row.get(alias))
        if value is not None:
            total += value
            has_value = True
    return total if has_value else None


def _claim_filter_predicate(claim: Mapping[str, Any], aliases: Mapping[str, str]) -> tuple[Any, str]:
    """claim.filter → 行谓词；返回 (谓词或None, 可读描述)。"""
    filt = claim.get("filter")
    if not isinstance(filt, Mapping) or not filt:
        return None, ""
    alias = _resolve_alias(str(filt.get("column") or ""), aliases)
    values = [str(v) for v in (filt.get("values") or []) if v is not None]
    if not alias or not values:
        return (lambda row: False), ""
    wanted = set(values)

    def predicate(row: Mapping[str, Any]) -> bool:
        return str(row.get(alias, "")).strip() in wanted

    label = f"{filt.get('column')}∈{'/'.join(values)}"
    return predicate, label


def verify_claims(
    rows: Sequence[Mapping[str, Any]],
    claims: Sequence[Any],
    *,
    aliases: Mapping[str, str],
    additive_map: Mapping[str, bool] | None = None,
    truncated: bool = False,
) -> list[ClaimResult]:
    """C1 数学断言·claim 平台复算（纯函数）：模型自报数值用结果集重算核对。

    断言类型（对应四类数学断言）：
      - total：加总 = 自报值（可加性；带 filter 时先断言子集 ≤ 全集——子集不越界）；
      - share：部分/整体占比 = 自报值（份额归一；filter 必填）；
      - delta：compare 两期差值 = 自报值（变化量自洽）；
      - growth：两期变化率 = 自报值（变化量自洽·率形式）。

    跳过（skipped，不判失败）：指标登记 non_additive 的加总类断言（按登记跳过）、
    截断结果的整体断言（余组进 otherBucket，全集不可知）、compare 缺两期行、
    引用列/指标无法解析。载荷中的 verified/passed 等自报字段一律忽略。
    """
    results: list[ClaimResult] = []
    additive_map = additive_map or {}
    for index, raw in enumerate(claims):
        claim = raw if isinstance(raw, Mapping) else {}
        claim_id = str(claim.get("id") or f"claim_{index + 1}")
        metric_name = str(claim.get("metric") or "")
        claim_type = str(claim.get("type") or "").strip().lower()
        claimed = number(claim.get("value"))

        def skip(
            detail: str, *, cid: str = claim_id, name: str = metric_name, ctype: str = claim_type, val: Any = claimed
        ) -> ClaimResult:
            return ClaimResult(cid, name, ctype or "?", "skipped", val, None, detail)

        if claim_type not in CLAIM_TYPES:
            results.append(skip(f"未知断言类型 {claim_type or '(空)'}（允许 {sorted(CLAIM_TYPES)}）"))
            continue
        alias = _resolve_alias(metric_name, aliases)
        if not alias:
            results.append(skip(f"指标 {metric_name or '(空)'} 不在本次结果列中"))
            continue
        if claimed is None:
            results.append(skip("缺少自报数值 value"))
            continue

        is_additive = additive_map.get(metric_name, True)
        predicate, filter_label = _claim_filter_predicate(claim, aliases)
        subset_rows = [r for r in rows if predicate is None or predicate(r)]

        if claim_type in ("total", "share"):
            if not is_additive:
                results.append(skip(f"指标 {metric_name} 登记为不可加，跳过加总类断言"))
                continue
            if truncated:
                results.append(skip("结果已截断，余组聚合在 otherBucket，整体断言不可复算"))
                continue
            total_sum = _rows_sum(rows, alias)
            subset_sum = _rows_sum(subset_rows, alias) if predicate is not None else total_sum
            if subset_sum is None or total_sum is None:
                results.append(skip("结果行中没有可比对的数值"))
                continue
            if predicate is not None and subset_sum > total_sum + ABS_TOLERANCE:
                results.append(
                    ClaimResult(
                        claim_id,
                        metric_name,
                        claim_type,
                        "mismatch",
                        claimed,
                        subset_sum,
                        f"子集不越界失败：{filter_label} 加总 {subset_sum:g} 超过全集 {total_sum:g}",
                    )
                )
                continue
            if claim_type == "total":
                ok = within_tolerance(subset_sum, claimed)
                computed = subset_sum
                detail = (
                    "" if ok else f"加总（{'子集 ' + filter_label if filter_label else '全部行'}）复算 {subset_sum:g}"
                )
            else:  # share
                if predicate is None:
                    results.append(skip("share 断言必须携带 filter（份额 = 部分/整体）"))
                    continue
                if abs(total_sum) < ABS_TOLERANCE:
                    results.append(skip("全集加总为 0，份额不可计算"))
                    continue
                computed = subset_sum / total_sum
                ok = within_tolerance(computed, claimed)
                detail = "" if ok else f"份额复算 {computed:.4%}（{filter_label}）"
            results.append(
                ClaimResult(
                    claim_id, metric_name, claim_type, "verified" if ok else "mismatch", claimed, computed, detail
                )
            )
            continue

        # delta / growth：compare 两期（period 列）
        has_period = any(_PERIOD_COLUMN in r for r in rows)
        if not has_period:
            results.append(skip("delta/growth 断言需要 compare 查询的两期结果（period 列）"))
            continue
        current_rows = [r for r in subset_rows if str(r.get(_PERIOD_COLUMN, "")).lower() == "current"]
        previous_rows = [r for r in subset_rows if str(r.get(_PERIOD_COLUMN, "")).lower() == "previous"]
        if len(current_rows) != 1 or len(previous_rows) != 1:
            results.append(skip(f"分组（{filter_label or '全部'}）未命中唯一 current/previous 行"))
            continue
        cur = number(current_rows[0].get(alias))
        prev = number(previous_rows[0].get(alias))
        if cur is None or prev is None:
            results.append(skip("两期数值缺失，无法复算变化量"))
            continue
        if claim_type == "delta":
            computed = cur - prev
            ok = within_tolerance(computed, claimed)
            detail = "" if ok else f"两期差值复算 {computed:g}（{cur:g} - {prev:g}）"
        else:
            if abs(prev) < ABS_TOLERANCE:
                results.append(skip("基期为 0，变化率不可计算"))
                continue
            computed = (cur - prev) / prev
            ok = within_tolerance(computed, claimed)
            detail = "" if ok else f"变化率复算 {computed:.4%}（{cur:g} vs {prev:g}）"
        results.append(
            ClaimResult(claim_id, metric_name, claim_type, "verified" if ok else "mismatch", claimed, computed, detail)
        )
    return results


def build_column_aliases(resolved: Mapping[str, Any]) -> dict[str, str]:
    """契约 resolved 段 → {逻辑名: 结果列别名}；指标按 m{i}、维度按 d{i}，与编译器一致。"""
    aliases: dict[str, str] = {}
    for idx, metric in enumerate(item for item in (resolved.get("metrics") or []) if isinstance(item, Mapping)):
        name = str(metric.get("name") or "")
        if name:
            aliases.setdefault(name, f"m{idx}")
    dimensions = resolved.get("dimensions") or []
    for idx, dim in enumerate(item for item in dimensions if isinstance(item, Mapping)):
        logical = str(dim.get("logical") or dim.get("column") or "")
        if logical:
            aliases.setdefault(logical, f"d{idx}")
    return aliases
