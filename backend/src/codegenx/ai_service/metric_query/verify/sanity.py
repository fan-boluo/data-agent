"""G12 数值合理性、截断切分与列口径推导（纯函数）。

- check_numerical_sanity：比率列值域 / 计数列非负 / 小基数 / 同环比波动标注；
- split_truncated：LIMIT n+1 探测结果的展示切分与 other_bucket 聚合；
- derive_sanity_columns / build_card_info：编译期按指标卡声明推导校验列口径，
  执行侧零二次加载语义层。

容差规则与数值归一（within_tolerance / number）由 claims 复用。
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any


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


def number(value: Any) -> float | None:
    """仅接受实数（排除 bool）；无法转换返回 None。Decimal（DB numeric 返回）转换处理。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float, Decimal)):
        return float(value)
    return None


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
            value = number(row.get(column))
            if value is not None and (value < -tolerance or value > 1 + tolerance):
                violations.append(f"第 {index + 1} 行比率列 {column}={value} 超出 [0,1]")
        for column in count_set:
            value = number(row.get(column))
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
            key = tuple((str(k), str(row[k])) for k in sorted(row) if k != period_column and number(row[k]) is None)
            grouped[key][period] = row
        for key, periods in grouped.items():
            cur, prev = periods.get("current"), periods.get("previous")
            if cur is None or prev is None or not key:
                continue
            for column, prev_value in prev.items():
                if column == period_column:
                    continue
                p = number(prev_value)
                c = number(cur.get(column))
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


def build_card_info(card: Any) -> dict[str, Any]:
    """从语义层 MetricCard 提取 G12 列口径推导所需字段（防御式，缺省不猜）。"""
    expression = getattr(card, "expression", None)
    formula = getattr(card, "formula", None)
    return {
        "output_format": str(getattr(card, "output_format", "") or "").strip(),
        "aggregator": str((expression or {}).get("aggregator", "") or "").strip(),
        "is_additive": bool(getattr(card, "is_additive", True)),
        "formula_op": str((formula or {}).get("op", "") or "").strip().upper(),
    }
