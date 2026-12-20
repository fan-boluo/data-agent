"""派生指标公式树：校验与受控渲染（B4，按名称定向取数，无全量快照）。

形态（标准题集及指标设计V2.md §2.2）::

    {"op": "DIVIDE", "left": {"metric": "rented_order_cnt"}, "right": {"metric": "rentable_vehicle_cnt"}}

约束（受限格，模板外一律报错）：
  - op 白名单 ADD / SUBTRACT / MULTIPLY / DIVIDE，不接受其他算子；
  - 叶子只允许 ``{"metric": name}`` 引用已登记且 verified 的基础指标（有结构化
    expression），不允许内联字段 / SQL 片段；
  - 嵌套深度 ≤ 3，禁止环引用（派生指标引用自身或其祖先）；
  - v1 同源限制：公式树全部叶子指标必须来自同一物理表——跨表直接组合聚合会在
    JOIN 扇出侧放大（分子分母须各自按维度对齐后再相除，属对齐子查询形态，
    后续阶段实现），跨源公式树 fail-closed 并给出明确提示。

渲染：叶子经 render_metric_expression 生成受控聚合片段后按算子组合；
DIVIDE 的分母包 NULLIF(x, 0) 防零除。所有语义取数走 SemanticLookup，
按名字/字段定向访问指标、列 service，不搬运整个语义层。
"""

from __future__ import annotations

import inspect
from typing import Any

from codegenx.ai_service.metric_query.lookup import SemanticLookup
from codegenx.ai_service.semantic.semantic_meta import MetricCard

FORMULA_OPS = frozenset({"ADD", "SUBTRACT", "MULTIPLY", "DIVIDE"})

_MAX_DEPTH = 3

_OP_SQL = {
    "ADD": "+",
    "SUBTRACT": "-",
    "MULTIPLY": "*",
    "DIVIDE": "/",
}


async def _leaf_metric(raw: Any, lookup: SemanticLookup, owner: str) -> MetricCard:
    """公式叶子 → 已登记且 verified、带结构化度量的基础指标卡。"""
    if not isinstance(raw, dict):
        raise ValueError(f"公式叶子必须是 {{metric: 名称}} 对象: {raw!r}")
    extra = set(raw) - {"metric"}
    if extra:
        raise ValueError(f"公式叶子只允许引用已登记指标，不允许携带字段: {sorted(extra)}")
    name = str(raw.get("metric") or "").strip()
    if not name:
        raise ValueError("公式叶子缺少 metric 引用")
    matches = await lookup.match_metrics(name)
    if not matches:
        raise ValueError(f"公式叶子引用的指标未登记: {name}")
    card = matches[0]
    if card.status != "verified":
        raise ValueError(f"公式叶子引用的指标未审核: {card.name}")
    if not isinstance(card.expression, dict) or not card.expression:
        raise ValueError(f"公式叶子必须是基础度量指标（有 expression），不可嵌套派生: {card.name}")
    if name.strip().lower() == owner.strip().lower():
        raise ValueError(f"派生指标公式引用自身: {owner}")
    return card


async def collect_formula_leaves(
    formula: Any,
    lookup: SemanticLookup,
    owner: str,
    depth: int = 0,
) -> list[MetricCard]:
    """递归收集公式树叶子指标卡（按出现顺序去重）；非法结构抛 ValueError。

    v1 叶子只允许基础度量指标（expression），派生指标不可作为叶子，
    因此环引用在结构上不可能（叶子引用 owner 由 _leaf_metric 显式拒绝）；
    深度限制防失控嵌套。
    """
    if depth > _MAX_DEPTH:
        raise ValueError(f"公式树嵌套过深（>{_MAX_DEPTH} 层）: {owner}")
    if not isinstance(formula, dict):
        raise ValueError("公式必须是 {op, left, right} 对象")
    op = str(formula.get("op") or "").strip().upper()
    if op not in FORMULA_OPS:
        raise ValueError(f"不支持的公式算子: {op or '(空)'}（允许 {sorted(FORMULA_OPS)}）")
    if "left" not in formula or "right" not in formula:
        raise ValueError("公式缺少 left/right 操作数")
    extra = set(formula) - {"op", "left", "right"}
    if extra:
        raise ValueError(f"公式携带未定义键: {sorted(extra)}")

    leaves: list[MetricCard] = []
    for side in ("left", "right"):
        operand = formula.get(side)
        # 二元节点：仍是 {op,...} 结构；叶子：{"metric": name}
        is_node = isinstance(operand, dict) and "op" in operand
        if is_node:
            leaves.extend(await collect_formula_leaves(operand, lookup, owner, depth + 1))
        else:
            leaves.append(await _leaf_metric(operand, lookup, owner))
    return leaves


async def leaf_source_table(card: MetricCard, lookup: SemanticLookup) -> str:
    """叶子指标的物理来源表：优先 table_name 登记，否则按 expression 字段反解。"""
    registered = str(card.table_name or "").strip()
    if registered:
        return registered.lower()
    field = str((card.expression or {}).get("field") or "").strip()
    matches = await lookup.match_columns(field) if field else []
    if matches:
        return f"{matches[0].schema}.{matches[0].table}".lower()
    return ""


async def render_formula(
    formula: Any,
    lookup: SemanticLookup,
    leaf_render,
    owner: str,
    depth: int = 0,
) -> str:
    """递归渲染公式树为受控 SQL 片段。

    leaf_render(card) → 该叶子指标的聚合 SQL 片段（由调用方提供，
    通常是 render_metric_expression(card.expression, lookup, card.name)），
    可为同步或异步可调用对象。DIVIDE 分母包 NULLIF(x, 0)，其余算子直接组合；
    结果整体加括号。
    """
    if depth > _MAX_DEPTH:
        raise ValueError(f"公式树嵌套过深（>{_MAX_DEPTH} 层）: {owner}")
    if not isinstance(formula, dict):
        raise ValueError("公式必须是 {op, left, right} 对象")
    op = str(formula.get("op") or "").strip().upper()
    if op not in FORMULA_OPS:
        raise ValueError(f"不支持的公式算子: {op or '(空)'}")
    if "left" not in formula or "right" not in formula:
        raise ValueError("公式缺少 left/right 操作数")

    async def render_side(operand: Any) -> str:
        # 节点侧：render_formula 自带外层括号；叶子侧：补括号保证组合优先级
        if isinstance(operand, dict) and "op" in operand:
            return await render_formula(operand, lookup, leaf_render, owner, depth + 1)
        card = await _leaf_metric(operand, lookup, owner)
        rendered = leaf_render(card)
        if inspect.isawaitable(rendered):
            rendered = await rendered
        return f"({rendered})"

    left_sql = await render_side(formula.get("left"))
    right_sql = await render_side(formula.get("right"))
    if op == "DIVIDE":
        return f"({left_sql} / NULLIF({right_sql}, 0))"
    return f"({left_sql} {_OP_SQL[op]} {right_sql})"


def formula_description(formula: Any) -> str:
    """公式树 → 人类可读描述（审计 note 用），如 rented_order_cnt / rentable_vehicle_cnt。"""
    if not isinstance(formula, dict):
        return ""
    op = str(formula.get("op") or "").strip().upper()
    symbol = _OP_SQL.get(op, op)

    def describe(operand: Any) -> str:
        if isinstance(operand, dict) and "op" in operand:
            return formula_description(operand)
        if isinstance(operand, dict):
            return str(operand.get("metric") or "?")
        return "?"

    return f"{describe(formula.get('left'))} {symbol} {describe(formula.get('right'))}"


def check_version_routing(cards: list[MetricCard], start: Any, end: Any) -> list[str]:
    """口径生效日版本路由（设计：跨 effective_from 区间拆分计算 + 变更日提示）。

    当前 meta_metric 一名一版本（旧版本口径行未登记），无法对历史段用旧口径
    重算——按设计"用当前版本回溯算历史"绝对禁止，因此：

    - 查询区间整体早于生效日 → 拒绝（新口径未生效，无可用版本）；
    - 区间跨越生效日 → 拒绝并提示口径变更日，请拆分查询或登记历史版本；
    - 区间整体在生效日之后 → 放行（一致性 note 由调用方补充）。

    返回冲突文案列表（空 = 放行）。
    """
    conflicts: list[str] = []
    if start is None or end is None:
        return conflicts
    for card in cards:
        effective = card.effective_from
        if effective is None:
            continue
        try:
            q_start = start.date() if hasattr(start, "date") else start
            q_end = end.date() if hasattr(end, "date") else end
        except (ValueError, AttributeError):
            continue
        label = card.biz_name or card.name
        if q_end < effective:
            conflicts.append(
                f"指标 {label} 的新口径自 {effective.isoformat()} 生效，查询区间（{q_start.isoformat()}"
                f" ~ {q_end.isoformat()}）早于生效日，无可用口径版本"
            )
        elif q_start < effective <= q_end:
            conflicts.append(
                f"指标 {label} 的口径于 {effective.isoformat()} 变更，查询区间跨越变更日；"
                "旧版本口径未登记，无法拆分计算，请把查询拆到变更日前后分别执行"
                "（或在语义层登记历史版本后重试）"
            )
    return conflicts
