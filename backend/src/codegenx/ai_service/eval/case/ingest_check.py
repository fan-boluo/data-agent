"""题集入库语义校验（纯函数，无 DB 依赖）。

JSON Schema 结构校验在 case/constants.py + case/service.py；本模块负责 Schema 无法表达的运行时语义：
  - tables_used 与 sql.query 引用表集合一致性
  - row_count > window 时 order_by 必填，且列名存在
  - ratio_columns 列名必须存在于 expected_result.columns
  - SQL 特征强绑定校验（设计 §2.3.4，check_binding）：LIMIT/DISTINCT/除法/COUNT/JSONB
    等特征与 compare 配置的强制关系
  - 题目文本 ↔ compare 配置一致性（轻量关键词告警）
  - 问数标注（A5）：gold_slots 可解析为 QueryIntent、answer_expected ↔ should_clarify
    ↔ gold_metric_ids ↔ clarify_candidate_ids 交叉一致

输入为题集 JSON 的 case 对象与回填的 expected_result（可为 None），
输出 [{level: error|warning, msg}]——error 阻断入库，warning 退回出题人确认。
"""

from __future__ import annotations

import json
import re

from codegenx.ai_service.metric_query.constants import QAError
from codegenx.ai_service.metric_query.intention.intent import QueryIntent

_TABLE_RE = re.compile(r'(?is)\b(?:from|join)\s+([\w".`]+(?:\s*,\s*[\w".`]+)*)')
_LIMIT_RE = re.compile(r"(?is)\blimit\s+\d+")
_DISTINCT_RE = re.compile(r"(?is)\bdistinct\b")
_COUNT_RE = re.compile(r"(?is)\bcount\s*\(")
_NULLS_RE = re.compile(r"(?is)\bnulls\s+(first|last)\b")
_WINDOW_RANK_RE = re.compile(r"(?is)\b(row_number|rank|dense_rank)\s*\(")
# 题面排序语义（正/反向一致性共用）：排列/升降序/前N/最值/Top
_SORT_HINT_RE = re.compile(
    r"(排序|排名|排列|升序|降序|前\s*\d|前几|前N|top\s*\d*|最高|最低|最大|最小|最多|最少|最新|最早)", re.I
)
# 题面金额语义：金额列 round 属设计约定，题面出现金额词即视为有语义基础
_MONEY_HINT_RE = re.compile(r"(金额|总额|合计|平均|租金|价格|单价|费用|售价|挂牌价|销量|营收)")


def check_binding(case: dict, expected: dict | None) -> list[dict]:
    """设计 §2.3.4 强绑定关系的 SQL 特征校验（JSON Schema 解析不了 SQL，由入库程序执行）。

    输入 case 为题集 JSON 的 SQL 题对象，expected 为回填结果（可为 None）；
    返回 [{level: error|warning, msg}]——error 阻断入库，warning 退回出题人确认。
    Schema 已强制的同项（如 sort_limit⇒order_sensitive）此处作双保险重复校验。
    """
    issues: list[dict] = []
    sql_obj = case.get("sql") or {}
    sql = sql_obj.get("query") or ""
    compare_cfg = sql_obj.get("compare") or {}
    rows_cfg = compare_cfg.get("rows") or {}
    values_cfg = compare_cfg.get("values") or {}
    cats = {str(c).lower() for c in (case.get("category") or [])}
    question = str(case.get("question") or "")
    order_by = rows_cfg.get("order_by") or []
    ignore_dup = rows_cfg.get("ignore_duplicates")
    order_sensitive = rows_cfg.get("order_sensitive")
    ratio_cols = values_cfg.get("ratio_columns") or []
    dec = values_cfg.get("decimal") or {}
    dec_cols = dec.get("columns") or {}
    dec_mode = dec.get("mode")

    # ── 排序类：sort_limit / window_rank（含 SQL 特征 LIMIT / 窗口函数）⇒ order_sensitive
    has_limit = bool(_LIMIT_RE.search(sql))
    has_rank = bool(_WINDOW_RANK_RE.search(sql))
    if ({"sort_limit", "window_rank"} & cats) or has_limit or has_rank:
        if order_sensitive is not True:
            tag = (
                "sort_limit/window_rank"
                if ({"sort_limit", "window_rank"} & cats)
                else ("LIMIT" if has_limit else "窗口排名")
            )
            issues.append({"level": "error", "msg": f"SQL 含 {tag}，必须 rows.order_sensitive=true"})
        # LIMIT 题排序唯一性：order_by 组合在参考结果中必须无并列（tie-breaker）
        if has_limit:
            if not order_by:
                issues.append(
                    {"level": "warning", "msg": "SQL 含 LIMIT 但未配置 rows.order_by，无法校验并列排序唯一性"}
                )
            elif expected:
                issues.extend(_check_order_unique(expected, order_by, sql))

    # ── 去重类：参考 SQL 含 DISTINCT（考察去重）⇒ ignore_duplicates 必须为 false
    if _DISTINCT_RE.search(sql) and ignore_dup is True:
        issues.append(
            {"level": "error", "msg": "参考 SQL 含 DISTINCT，必须 rows.ignore_duplicates=false（漏 DISTINCT 必须判错）"}
        )
    # ignore_duplicates=true 本身即声明"业务不关心重复"，反之参考结果有重复行时提示显式设置
    if ignore_dup is not True and expected and _has_duplicate_rows(expected):
        issues.append(
            {
                "level": "warning",
                "msg": "参考结果存在完全重复行但未设 ignore_duplicates=true；若业务不关心重复请显式设置",
            }
        )

    # ── 计数类：COUNT ⇒ decimal exact（mode=exact 或 columns 中对计数列设 exact）
    if _COUNT_RE.search(sql):
        has_exact = dec_mode == "exact" or any(
            str(v.get("mode") if isinstance(v, dict) else v).lower() == "exact" for v in dec_cols.values()
        )
        if not has_exact:
            issues.append(
                {
                    "level": "warning",
                    "msg": "参考 SQL 含 COUNT，计数列应 decimal.mode=exact 或在 decimal.columns 中设 exact",
                }
            )

    # ── 比率类：SQL 含除法 ⇒ ratio_columns；ratio_columns 非空 ⇒ decimal.columns 必填且比率列 places=4
    has_division = "/" in sql
    if has_division and not ratio_cols:
        issues.append(
            {"level": "warning", "msg": "SQL 含除法表达式但未声明 values.ratio_columns（比率列需强制空值 strict）"}
        )
    if ratio_cols:
        if not dec_cols:
            issues.append({"level": "error", "msg": "ratio_columns 非空时必须在 values.decimal.columns 中配置比率列"})
        for rc in ratio_cols:
            cfg = dec_cols.get(str(rc))
            places = cfg.get("places") if isinstance(cfg, dict) else None
            if places is not None and int(places) != 4:
                issues.append({"level": "warning", "msg": f"比率列 {rc} 建议 decimal.places=4（设计 §2.3.4）"})

    # ── 聚合金额：aggregation 且题面涉及金额 ⇒ decimal round
    if "aggregation" in cats and dec_mode != "round" and any(k in question for k in ("金额", "总额", "合计", "平均")):
        issues.append(
            {"level": "warning", "msg": "aggregation 且题面涉及金额，建议 values.decimal={mode: round, places: 2}"}
        )

    # ── JSONB / 数组：category 声明时结果列类型必须为 json/array，不得 string
    if {"jsonb", "array"} & cats and expected:
        col_types = {str(c.get("type", "")).lower() for c in (expected.get("columns") or [])}
        if not ({"json", "array"} & col_types):
            issues.append(
                {
                    "level": "warning",
                    "msg": "category 含 jsonb/array 但参考结果未检测到 json/array 类型列"
                    "（该列被推断为 string，键序差异会误判）",
                }
            )

    # ── 反向：compare 显式改变默认语义的配置应在题目文本中有对应语义（§2.3.4 落地段）。
    # ignore_duplicates=false 为默认值，显式写出不算语义声明，不做反向检查。
    if order_sensitive is True and not _SORT_HINT_RE.search(question):
        issues.append({"level": "warning", "msg": "order_sensitive 显式设为 true，但题目文本无排序语义，请确认一致"})
    if ratio_cols and not any(k in question for k in ("比率", "占比", "同比", "环比", "比例", "率")):
        issues.append({"level": "warning", "msg": "ratio_columns 已配置，但题目文本无比率语义，请确认一致"})
    if dec_mode == "round" and not (
        _MONEY_HINT_RE.search(question) or any(k in question for k in ("小数", "保留", "四舍五入"))
    ):
        issues.append({"level": "warning", "msg": "decimal.mode=round，但题目文本无小数位/金额语义，请确认一致"})
    return issues


def check_metric_query(case: dict) -> list[dict]:
    """问数标注（A5）语义校验：Schema 管结构，本函数管 QueryIntent 可解析性与交叉一致。

    仅对 track=metric_query 的题生效；老题（无 track / track=sql）直接放行。
    返回 [{level, msg}]，error 阻断入库，warning 退回出题人确认。
    """
    issues: list[dict] = []
    if case.get("track") != "metric_query":
        return issues
    mq = case.get("metric_query") or {}
    case_id = str(case.get("id") or "")

    # gold_slots 必须能解析成合法 QueryIntent（白名单字段 + 注入扫描复用契约层）
    gold_slots = mq.get("gold_slots")
    if not isinstance(gold_slots, dict):
        issues.append({"level": "error", "msg": "metric_query.gold_slots 必须是对象"})
    else:
        try:
            QueryIntent.parse(gold_slots)
        except QAError as exc:
            issues.append(
                {
                    "level": "error",
                    "msg": f"题 {case_id} metric_query.gold_slots 不可解析为 QueryIntent: {exc.message}",
                }
            )

    gold_metric_ids = mq.get("gold_metric_ids") or []
    candidates = mq.get("clarify_candidate_ids") or []
    should_clarify = mq.get("should_clarify")
    answer_expected = mq.get("answer_expected")

    # should_clarify=true ⇒ 必须有真实候选（Schema 只管存在，不管非空）
    if should_clarify is True and not candidates:
        issues.append({"level": "error", "msg": f"题 {case_id} should_clarify=true 但 clarify_candidate_ids 为空"})
    # 歧义题不应写死唯一 gold 指标；澄清候选即 gold
    if should_clarify is True and gold_metric_ids:
        issues.append(
            {"level": "warning", "msg": f"题 {case_id} 歧义题填了 gold_metric_ids，C3 不计入口径正确率，请确认是否多余"}
        )

    # reject：告知未收录而非反问，不应有 gold 指标，也不应配置澄清候选
    if answer_expected == "reject":
        if gold_metric_ids:
            issues.append({"level": "error", "msg": f"题 {case_id} answer_expected=reject 但 gold_metric_ids 非空"})
        if candidates:
            issues.append(
                {"level": "warning", "msg": f"题 {case_id} answer_expected=reject 不应配澄清候选（拒答≠澄清）"}
            )
    # direct：直答题必须给出至少一个 gold 指标，且不应配澄清候选
    if answer_expected == "direct":
        if not gold_metric_ids:
            issues.append({"level": "error", "msg": f"题 {case_id} answer_expected=direct 但 gold_metric_ids 为空"})
        if candidates:
            issues.append({"level": "warning", "msg": f"题 {case_id} answer_expected=direct 不应配澄清候选"})

    # gold_slots 逻辑名数量应与 gold 指标数一致（都是业务显示名，顺序一致即可）；
    # 派生指标题按 V2 规范 metrics 为空、名字填在 derived，故两者合并计数
    if isinstance(gold_slots, dict) and gold_metric_ids:
        slot_metrics = (gold_slots.get("metrics") or []) + (gold_slots.get("derived") or [])
        if len(slot_metrics) != len(gold_metric_ids):
            issues.append(
                {
                    "level": "warning",
                    "msg": f"题 {case_id} gold_slots.metrics+derived 数量 {len(slot_metrics)} 与 gold_metric_ids {len(gold_metric_ids)} 不一致",
                }
            )
    return issues


def _has_duplicate_rows(expected: dict) -> bool:
    """expected_result.rows 是否存在完全重复行（规范化为 JSON 串比较）。"""
    seen = set()
    for r in expected.get("rows") or []:
        key = json.dumps(r, sort_keys=True, ensure_ascii=False, default=str)
        if key in seen:
            return True
        seen.add(key)
    return False


def _check_order_unique(expected: dict, order_by: list, sql: str) -> list[dict]:
    """LIMIT 题 tie-breaker 校验：order_by 组合值在参考结果中必须唯一；
    order_by 列含 NULL 且参考 SQL 未显式写 NULLS FIRST/LAST 时告警（设计 §2.3.4）。"""
    issues: list[dict] = []
    columns = expected.get("columns") or []
    name_idx = {str(c.get("name", "")).lower(): i for i, c in enumerate(columns)}
    cols = [str(o.get("name", "")).lower() for o in order_by]
    if not all(c in name_idx for c in cols):
        return issues  # 列名缺失已由 runtime_checks 报 error，此处跳过
    seen: set[tuple] = set()
    null_cols: list[str] = []
    for r in expected.get("rows") or []:
        combo = []
        for c in cols:
            v = r[name_idx[c]]
            combo.append(str(v))
            if v is None and c not in null_cols:
                null_cols.append(c)
        key = tuple(combo)
        if key in seen:
            issues.append(
                {
                    "level": "error",
                    "msg": f"rows.order_by 组合 {cols} 在参考结果中存在并列值，"
                    f"ORDER BY 需追加唯一键兜底（tie-breaker）",
                }
            )
            break
        seen.add(key)
    if null_cols and not _NULLS_RE.search(sql):
        issues.append(
            {"level": "warning", "msg": f"order_by 列 {null_cols} 含 NULL，参考 SQL 应显式写 NULLS FIRST/LAST"}
        )
    return issues


def parse_tables(sql: str) -> set[str]:
    """粗提取 SQL 引用的表（取末段名，小写）；仅用于 tables_used 一致性校验。"""
    tables: set[str] = set()
    for m in _TABLE_RE.finditer(sql or ""):
        for tok in m.group(1).split(","):
            tok = tok.strip().strip('"`').split()[0]
            leaf = tok.split(".")[-1].lower()
            if leaf and leaf not in ("select",):
                tables.add(leaf)
    return tables


def runtime_checks(case: dict, expected: dict | None, default_window: int) -> list[dict]:
    """运行时语义校验，返回 [{level: error|warning, msg}]。"""
    issues: list[dict] = []
    # 问数标注校验对所有 answer_type 生效（行为题=text 也要校验），放在 text 早退之前
    issues.extend(check_metric_query(case))
    answer_type = case.get("answer_type")
    if answer_type == "text":
        return issues  # 文本题无 expected_result，运行时校验由 Schema 覆盖
    sql = case.get("sql") or {}
    compare_cfg = sql.get("compare") or {}
    rows_cfg = compare_cfg.get("rows") or {}
    values_cfg = compare_cfg.get("values") or {}
    question = str(case.get("question") or "")

    # tables_used 与 sql.query 引用表一致性
    tables_used = {str(t).split(".")[-1].lower() for t in (case.get("tables_used") or [])}
    referenced = parse_tables(sql.get("query") or "")
    missing = tables_used - referenced
    if missing:
        issues.append({"level": "error", "msg": f"tables_used 声明的表未在参考 SQL 中引用：{sorted(missing)}"})
    extra = referenced - tables_used
    if extra:
        issues.append({"level": "warning", "msg": f"参考 SQL 引用了 tables_used 之外的表：{sorted(extra)}"})

    # §2.3.4 强绑定关系：SQL 特征类 + 回填后校验（expected 可为 None，两项自动降级跳过）
    issues.extend(check_binding(case, expected))

    if expected is None:
        return issues
    col_names = {str(c.get("name", "")).lower() for c in (expected.get("columns") or [])}
    row_count = int(expected.get("row_count") or 0)
    window = int(rows_cfg.get("window") or default_window)

    # row_count > window ⇒ order_by 必填
    if row_count > window and not (rows_cfg.get("order_by") or []):
        issues.append(
            {"level": "error", "msg": f"参考结果 {row_count} 行超过 window={window}，但 rows.order_by 未填写"}
        )
    # order_by 列名必须存在
    for ob in rows_cfg.get("order_by") or []:
        name = str(ob.get("name", "")).lower()
        if name and name not in col_names:
            issues.append({"level": "error", "msg": f"order_by 列 {ob.get('name')} 不在参考结果列中"})
    # ratio_columns 列名必须存在
    for rc in values_cfg.get("ratio_columns") or []:
        if str(rc).lower() not in col_names:
            issues.append({"level": "error", "msg": f"ratio_columns 列 {rc} 不在参考结果列中"})
    # decimal.columns 列名存在性
    for dc in (values_cfg.get("decimal") or {}).get("columns") or {}:
        if str(dc).lower() not in col_names:
            issues.append({"level": "warning", "msg": f"decimal.columns 列 {dc} 不在参考结果列中"})

    # 题目文本 ↔ compare 一致性（轻量关键词告警）
    q = question.lower()
    if ("去重" in question or "distinct" in q) and rows_cfg.get("ignore_duplicates") is True:
        issues.append({"level": "warning", "msg": "题目提到去重，但 ignore_duplicates=true（考察去重能力应为 false）"})
    if _SORT_HINT_RE.search(question) and not rows_cfg.get("order_sensitive"):
        issues.append({"level": "warning", "msg": "题目涉及排序/Top-N，但 order_sensitive 未设为 true"})
    if (("保留" in question and "小数" in question) or "几位小数" in question) and (
        values_cfg.get("decimal") or {}
    ).get("mode") != "round":
        issues.append({"level": "warning", "msg": "题目提到小数位数，但 decimal.mode 非 round"})
    return issues
