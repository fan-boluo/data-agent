"""契约结果验算：结果指纹一致性 + 执行前语义版本校验。

semanticBinding 校验：契约携带的指标定义哈希与库中当前定义比对，
不一致即 E_SEMANTIC_STALE，旧契约停止执行并要求重编译（《语义层设计》§6）。
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from codegenx.ai_service.semantic.metrics.metric_binding import binding_matches

# 契约指纹覆盖的载荷键（与 compiler.compile_query 的 payload 同口径）
_FINGERPRINT_KEYS = (
    "intent",
    "resolved",
    "join_plan",
    "row_scope",
    "column_policy",
    "permission_version",
    "sql",
    "params",
)


def contract_fingerprint(contract: Mapping[str, Any]) -> str:
    """按编译期同口径重算契约指纹：执行期对比存储值即可发现落库后被篡改。

    注意与 result_fingerprint（结果行哈希）是两个维度，不可互相比较。
    """
    payload = {key: contract.get(key) for key in _FINGERPRINT_KEYS}
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


@dataclass(frozen=True)
class SanityReport:
    """G12 数值合理性结果：violations 阻断（口径不可信），annotations 仅提示。"""

    violations: tuple[str, ...] = ()
    annotations: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.violations

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "violations": list(self.violations), "annotations": list(self.annotations)}


def _number(value: Any) -> float | None:
    """仅接受实数（排除 bool）；无法转换返回 None。Decimal（DB numeric 返回）转换处理。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float, Decimal)):
        return float(value)
    return None


# ═══════════════════════════════════════════════════════════
# C1 验算器：数学断言（容差取宽）+ 行内公式复算 + claim 平台复算
# ═══════════════════════════════════════════════════════════

# 容差规则（设计定版）：绝对 1e-6 与相对 0.5% 取宽——任一满足即通过
ABS_TOLERANCE = 1e-6
REL_TOLERANCE = 0.005


def within_tolerance(
    a: float,
    b: float,
    *,
    abs_tol: float = ABS_TOLERANCE,
    rel_tol: float = REL_TOLERANCE,
) -> bool:
    """数值比对容差（纯函数）：|a-b| ≤ max(绝对容差, 相对容差×较大基数) 即通过。

    「取宽」= 绝对与相对两条标准任一满足即可，避免大数被绝对容差误杀、
    小数被相对容差误放。
    """
    diff = abs(a - b)
    if diff <= abs_tol:
        return True
    return rel_tol > 0 and diff <= rel_tol * max(abs(a), abs(b))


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
        return _number(row.get(f"m{idx}"))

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
            value = _number(row.get(alias))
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
        value = _number(row.get(alias))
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
        claimed = _number(claim.get("value"))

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
        cur = _number(current_rows[0].get(alias))
        prev = _number(previous_rows[0].get(alias))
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


def check_numerical_sanity(
    rows: Sequence[Mapping[str, Any]],
    *,
    ratio_columns: Sequence[str] = (),
    count_columns: Sequence[str] = (),
    small_sample_rows: int = 0,
    volatility_ratio: float = 0.0,
    period_column: str = "period",
    max_annotations: int = 8,
) -> SanityReport:
    """G12 数值合理性（纯函数，执行后回调）。

    - ratio_columns：比率列，值须 ∈[0,1]（容差 1e-9）；越界为阻断违规。
    - count_columns：计数列，值须 ≥0（容差 1e-9）；负数为阻断违规。
    - small_sample_rows>0 且 0<行数<阈值：标注"小基数仅供参考"。
    - volatility_ratio>0 且结果含 current/previous 两期：同键数值变化超阈值标注（附基数）。

    列均为逻辑输出名，由调用方按指标口径卡声明（output_format/is_additive）传入；
    未声明的列不做值域断言（不凭列名猜测口径，避免误伤）。
    """
    tolerance = 1e-9
    violations: list[str] = []
    annotations: list[str] = []
    ratio_set = {str(c) for c in ratio_columns if c}
    count_set = {str(c) for c in count_columns if c}

    for index, row in enumerate(rows):
        for column in ratio_set:
            value = _number(row.get(column))
            if value is not None and (value < -tolerance or value > 1 + tolerance):
                violations.append(f"第 {index + 1} 行比率列 {column}={value} 超出 [0,1]")
        for column in count_set:
            value = _number(row.get(column))
            if value is not None and value < -tolerance:
                violations.append(f"第 {index + 1} 行计数列 {column}={value} 为负")

    if small_sample_rows > 0 and 0 < len(rows) < small_sample_rows:
        annotations.append(f"小基数（{len(rows)} 行 < {small_sample_rows}），结果仅供参考")

    if volatility_ratio > 0 and rows and any(period_column in r for r in rows):
        grouped: dict[tuple, dict[str, Mapping[str, Any]]] = defaultdict(dict)
        for row in rows:
            period = str(row.get(period_column, "")).strip().lower()
            if period not in ("current", "previous"):
                continue
            key = tuple((str(k), str(row[k])) for k in sorted(row) if k != period_column and _number(row[k]) is None)
            grouped[key][period] = row
        for key, periods in grouped.items():
            cur, prev = periods.get("current"), periods.get("previous")
            if cur is None or prev is None or not key:
                continue
            for column, prev_value in prev.items():
                if column == period_column:
                    continue
                p = _number(prev_value)
                c = _number(cur.get(column))
                if p is None or c is None or abs(p) < tolerance:
                    continue
                change = abs(c - p) / abs(p)
                if change > volatility_ratio:
                    label = ",".join(f"{k}={v}" for k, v in key[:2])
                    annotations.append(f"{label} 的 {column} 两期变化 {change:.0%} 超阈值（基数 {p}）")
                    if len(annotations) >= max_annotations:
                        break
            if len(annotations) >= max_annotations:
                break

    return SanityReport(violations=tuple(dict.fromkeys(violations)), annotations=tuple(annotations))


def semantic_bindings_stale(contract: Mapping[str, Any], current_bindings: Mapping[str, str]) -> list[str]:
    """返回语义版本已变更的指标名；契约未携带 binding 的旧指标跳过（向后兼容）。

    contract 取契约 JSON，指标定义位于 resolved.metrics[].semantic_binding；
    current_bindings 为编译期快照/库中当前 {指标名: binding} 映射。
    """
    resolved = contract.get("resolved") or {}
    metrics = resolved.get("metrics") if isinstance(resolved, Mapping) else []
    stale: list[str] = []
    for metric in metrics or []:
        if not isinstance(metric, Mapping):
            continue
        name = str(metric.get("name") or "")
        stored = str(metric.get("semantic_binding") or "")
        if not name or not stored:
            continue
        if not binding_matches(stored, current_bindings.get(name, "")):
            stale.append(name)
    return stale


def permission_version_stale(contract: Mapping[str, Any], current_version: str) -> bool:
    """权限版本变更判定（纯函数）：契约冻结时的版本与当前解析版本不一致即失效。

    旧契约未携带 permission_version 时跳过（向后兼容），新契约版本为空同样跳过，
    避免因历史数据缺字段误拒所有旧契约。
    """
    stored = str(contract.get("permission_version") or "")
    current = str(current_version or "")
    return bool(stored and current and stored != current)


def fingerprint_matches(previous: str, current: str) -> bool:
    return bool(previous and current and previous == current)


def consistency_warning(previous: str, current: str) -> str | None:
    """两次执行指纹不一致时返回可读提示，供模型在报告中标注口径漂移。"""
    if not previous or not current or previous == current:
        return None
    return f"结果指纹漂移：历史 {previous[:12]}… vs 当前 {current[:12]}…，建议核对数据口径与时间范围"


# ═══════════════════════════════════════════════════════════
# B7 截断处理：LIMIT n+1 探测 + other_bucket 聚合
# ═══════════════════════════════════════════════════════════


@dataclass(frozen=True)
class TruncationReport:
    """截断切分结果：visible 为展示行；截断时 other_bucket 给出未展示组的聚合。"""

    visible: list[dict[str, Any]] = field(default_factory=list)
    truncated: bool = False
    other_bucket: dict[str, Any] = field(default_factory=dict)
    total_groups: int | None = None  # 截断时未知（≥ limit+1）；未截断时 = 实际行数

    def to_dict(self) -> dict[str, Any]:
        return {
            "truncated": self.truncated,
            "other_bucket": self.other_bucket,
            "total_groups": self.total_groups,
        }


def _sum_numeric(rows: Sequence[Mapping[str, Any]], column: str) -> float | None:
    total = 0.0
    has_value = False
    for row in rows:
        value = row.get(column)
        if isinstance(value, bool) or value is None:
            continue
        if isinstance(value, (int, float, Decimal)):
            total += float(value)
            has_value = True
    return total if has_value else None


def split_truncated(
    rows: Sequence[Mapping[str, Any]],
    limit: int,
    *,
    aggregate: bool = True,
) -> TruncationReport:
    """LIMIT n+1 截断判定（纯函数）：编译器取 n+1 行，本函数切出前 n 行展示。

    - 行数 ≤ limit：未截断，total_groups = 实际行数（精确值）；
    - 行数 > limit：截断，展示前 limit 行；aggregate=True（聚合查询）时把
      limit 之外的组按数值列求和进 other_bucket（附 group_count）；
      明细查询（aggregate=False）只提示"还有更多行"，不做求和。
    - total_groups 截断时为 None（n+1 探测无法得知精确总数，不做额外 COUNT 查询）。
    """
    all_rows = [dict(r) for r in rows]
    limit = max(1, int(limit or 1))
    if len(all_rows) <= limit:
        return TruncationReport(
            visible=all_rows,
            truncated=False,
            other_bucket={},
            total_groups=len(all_rows),
        )

    visible = all_rows[:limit]
    rest = all_rows[limit:]
    other: dict[str, Any] = {"group_count": len(rest)}
    if aggregate:
        sums: dict[str, float] = {}
        for column in sorted(all_rows[0].keys()):
            if any(column in r for r in rest):
                total = _sum_numeric(rest, column)
                if total is not None:
                    sums[column] = total
        if sums:
            other["sums"] = sums
    return TruncationReport(
        visible=visible,
        truncated=True,
        other_bucket=other,
        total_groups=None,
    )


# ── G12 列口径推导（编译期声明 → 执行期校验列，纯函数） ─────────────

# 比率类 output_format 枚举（G12 校验列值 ∈ [0,1]；percent 为主登记值，其余为兼容别名）
RATIO_OUTPUT_FORMATS = {"percent", "ratio", "rate"}
# 计数类聚合器（G12 校验列值 ≥ 0）
COUNT_AGGREGATORS = {"COUNT", "COUNT_DISTINCT"}


def derive_sanity_columns(
    metric_names: list[str],
    cards: dict[str, dict[str, Any]],
) -> tuple[list[str], list[str]]:
    """按指标卡声明推导 G12 数值合理性列口径（纯函数，B2 遗留联动）。

    规则（按编译器别名 m{idx} 对应 resolved.metrics 顺序）：
      - output_format ∈ 比率枚举（percent/ratio/rate）→ 比率列；
      - formula.op == DIVIDE（派生比率指标）→ 比率列；
      - aggregator ∈ COUNT/COUNT_DISTINCT → 计数列（is_additive 仅随卡声明保留，C1 验算器消费）；
      - 卡未登记 / 无声明 → 跳过，不猜测。
    返回 (ratio_columns, count_columns)，列名为结果集列别名（m0/m1/...）。
    """
    ratio_columns: list[str] = []
    count_columns: list[str] = []
    for idx, name in enumerate(metric_names):
        info = cards.get(name)
        if not info:
            continue
        alias = f"m{idx}"
        if (
            info.get("output_format", "").lower() in RATIO_OUTPUT_FORMATS
            or str(info.get("formula_op") or "").upper() == "DIVIDE"
        ):
            ratio_columns.append(alias)
        elif info.get("aggregator", "").upper() in COUNT_AGGREGATORS:
            count_columns.append(alias)
    return ratio_columns, count_columns
