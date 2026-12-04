"""结果比对核心（设计 docs/标准题集设计.md §4.3 / §4.7）——纯函数，无 DB 依赖。

SQL 题：gold 取自入库固化的 expected_result，pred 取自模型 SQL 执行结果；
按列类型归一化 → null_handling → decimal → 列对齐 → 行规范行序/去重/截断 → 逐格比对。
文本题：must_not → must_mention 机器初筛（人工复核在 P2）。
"""

# === 原 compare.py 全部内容，import 保持零依赖 ===

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

# NULL / 忽略单元格哨兵（用对象身份比较，避免与真实值混淆）
_NULL = object()
_IGNORED = object()

# 列类型枚举（与 expected_result.columns[].type 一致）
_NUMERIC_TYPES = {"integer", "number"}


class CannotConvert(Exception):
    """值无法按目标列类型对齐 → 判 wrong_columns。"""


class _Inv:
    """排序降序包装：反转比较结果（同列同类型，可比）。"""

    __slots__ = ("v",)

    def __init__(self, v: Any) -> None:
        self.v = v

    def _check(self, other: object) -> Any:
        if not isinstance(other, _Inv):
            return NotImplemented
        return other.v

    def __eq__(self, other: object) -> bool:
        o = self._check(other)
        return o is not NotImplemented and self.v == o

    def __lt__(self, other: object) -> bool:
        o = self._check(other)
        return o is not NotImplemented and self.v > o

    def __le__(self, other: object) -> bool:
        o = self._check(other)
        return o is not NotImplemented and self.v >= o

    def __gt__(self, other: object) -> bool:
        o = self._check(other)
        return o is not NotImplemented and self.v < o

    def __ge__(self, other: object) -> bool:
        o = self._check(other)
        return o is not NotImplemented and self.v <= o


# ============================================================ 类型对齐（§4.3 步骤 1）

def _parse_dt(s: str) -> datetime:
    """解析 ISO/PG 风格时间字符串（兼容纯日期），失败抛 ValueError。"""
    s = s.strip().replace("T", " ")
    s = re.sub(r"\.\d+", "", s)
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    raise ValueError(s)


def _format_interval(td: timedelta) -> str:
    """timedelta → 与 PG interval_out 对齐的规范化字符串（精度到秒）。"""
    total = int(td.total_seconds())
    sign = "-" if total < 0 else ""
    total = abs(total)
    days, rem = divmod(total, 86400)
    hh, rem = divmod(rem, 3600)
    mm, ss = divmod(rem, 60)
    base = f"{hh:02d}:{mm:02d}:{ss:02d}"
    if days:
        return f"{sign}{days} day{'s' if days != 1 else ''} {base}"
    return sign + base


def _parse_interval(s: str) -> timedelta:
    """解析 interval 字符串（PG 风格或 HH:MM:SS），失败抛 ValueError。"""
    s = s.strip()
    m = re.match(r"(?:(-?)(\d+)\s+days?\s+)?(-?\d{1,2}):(\d{2}):(\d{2})", s)
    if not m:
        raise ValueError(f"bad interval: {s}")
    neg_day, days, hh, mm, ss = m.groups()
    td = timedelta(
        days=int(days or 0), hours=int(hh), minutes=int(mm), seconds=int(ss))
    if neg_day == "-":
        td = -td
    return td


def _type_align(value: Any, col_type: str, ref_tz: ZoneInfo) -> Any:
    """值 → 目标列类型的原始可比形式；无法对齐抛 CannotConvert；空值返回 _NULL。"""
    if value is None:
        return _NULL
    if col_type == "integer":
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, int):
            return value
        if isinstance(value, (float, Decimal)):
            f = float(value)
            if f != f:  # NaN
                raise CannotConvert("nan")
            if f.is_integer():
                return int(f)
            raise CannotConvert(f"non-integer {value!r}")
        if isinstance(value, str):
            try:
                return int(value.strip())
            except ValueError:
                raise CannotConvert(f"int {value!r}") from None
        raise CannotConvert(f"int {value!r}")
    if col_type == "number":
        if isinstance(value, bool):
            return float(value)
        if isinstance(value, (int, float, Decimal)):
            f = float(value)
            if f != f:
                raise CannotConvert("nan")
            return f
        if isinstance(value, str):
            try:
                return float(value.strip())
            except ValueError:
                raise CannotConvert(f"number {value!r}") from None
        raise CannotConvert(f"number {value!r}")
    if col_type == "boolean":
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            low = value.strip().lower()
            if low in ("true", "t", "1", "yes"):
                return True
            if low in ("false", "f", "0", "no"):
                return False
        if isinstance(value, (int, float)) and value in (0, 1):
            return bool(value)
        raise CannotConvert(f"bool {value!r}")
    if col_type == "date":
        if isinstance(value, datetime):
            return value.strftime("%Y-%m-%d")
        if isinstance(value, date):
            return value.strftime("%Y-%m-%d")
        if isinstance(value, str):
            try:
                return _parse_dt(value).strftime("%Y-%m-%d")
            except ValueError:
                raise CannotConvert(f"date {value!r}") from None
        raise CannotConvert(f"date {value!r}")
    if col_type == "timestamp":
        if isinstance(value, datetime):
            return value.strftime("%Y-%m-%d %H:%M:%S")
        if isinstance(value, date):
            return f"{value.isoformat()} 00:00:00"
        if isinstance(value, str):
            try:
                return _parse_dt(value).strftime("%Y-%m-%d %H:%M:%S")
            except ValueError:
                raise CannotConvert(f"timestamp {value!r}") from None
        raise CannotConvert(f"timestamp {value!r}")
    if col_type == "timestamptz":
        # 钉到固定参考时区，避免部署环境漂移
        if isinstance(value, datetime):
            dt = value if value.tzinfo else value.replace(tzinfo=UTC)
            return dt.astimezone(ref_tz).strftime("%Y-%m-%d %H:%M:%S")
        if isinstance(value, str):
            try:
                # 尝试带时区解析
                for fmt in ("%Y-%m-%d %H:%M:%S%z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S"):
                    try:
                        dt = datetime.strptime(value.strip(), fmt)
                        break
                    except ValueError:
                        continue
                else:
                    raise CannotConvert(f"timestamptz {value!r}")
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=UTC)
                return dt.astimezone(ref_tz).strftime("%Y-%m-%d %H:%M:%S")
            except CannotConvert:
                raise
        raise CannotConvert(f"timestamptz {value!r}")
    if col_type == "time":
        if isinstance(value, time):
            return value.strftime("%H:%M:%S")
        if isinstance(value, datetime):
            return value.strftime("%H:%M:%S")
        if isinstance(value, timedelta):
            return _format_interval(value)
        if isinstance(value, str):
            try:
                datetime.strptime(value.strip(), "%H:%M:%S")
                return value.strip()
            except ValueError:
                raise CannotConvert(f"time {value!r}") from None
        raise CannotConvert(f"time {value!r}")
    if col_type == "interval":
        if isinstance(value, timedelta):
            return _format_interval(value)
        if isinstance(value, (int, float)):
            return _format_interval(timedelta(seconds=float(value)))
        if isinstance(value, str):
            try:
                return _format_interval(_parse_interval(value))
            except ValueError:
                raise CannotConvert(f"interval {value!r}") from None
        raise CannotConvert(f"interval {value!r}")
    if col_type in ("json", "array"):
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError:
                raise CannotConvert(f"json parse {value!r}") from None
        # 递归归一化嵌套数值后，规范化字符串（键序/空白不影响判等）
        return _normalize_json(value)
    # string（含未识别类型兜底）
    return str(value).strip()


def _normalize_json(obj: Any) -> Any:
    """递归把嵌套数值转成规范化形式，再 json.dumps(sort_keys)。"""
    if isinstance(obj, dict):
        return json.dumps(
            {k: _normalize_json(v) for k, v in obj.items()},
            sort_keys=True, ensure_ascii=False, default=str)
    if isinstance(obj, (list, tuple)):
        return json.dumps(
            [_normalize_json(v) for v in obj],
            sort_keys=True, ensure_ascii=False, default=str)
    if isinstance(obj, Decimal):
        return float(obj)
    return obj


# ============================================================ 单元格归一化（null_handling）

def _norm_cell(value: Any, col_type: str, col_name: str, values_cfg: dict, ref_tz: ZoneInfo,
               ratio_cols: set[str]) -> Any:
    """单格归一化：类型对齐 → null_handling。数值列保留原始 float，舍入/容差在比对时应用。

    返回 _NULL / _IGNORED / 原始可比值；类型对齐失败抛 CannotConvert。
    """
    is_ratio = col_name.lower() in ratio_cols
    v = _type_align(value, col_type, ref_tz)
    if v is _NULL:
        # 比率列空值恒 strict（设计 §4.3）
        nh = "strict" if is_ratio else values_cfg.get("null_handling", "strict")
        if nh == "coalesce":
            return 0 if col_type in _NUMERIC_TYPES else ""
        if nh == "any":
            return _IGNORED
        return _NULL
    return v


def _decimal_rule(col_name: str, values_cfg: dict) -> dict:
    """取某列的 decimal 规则：列级覆盖优先，否则整题默认。"""
    default = values_cfg.get("decimal") or {}
    cols = (default.get("columns") or {}) if isinstance(default, dict) else {}
    override = None
    for k, v in cols.items():
        if k.lower() == col_name.lower():
            override = v
            break
    if override:
        merged = dict(default)
        merged.pop("columns", None)
        merged.update(override)
        return merged
    return default


def _round_str(v: float, places: int) -> str:
    """ROUND_HALF_UP（远离零）舍入到 places 位，返回字符串避免浮点噪声。"""
    q = Decimal(1).scaleb(-places)
    try:
        return str(Decimal(str(v)).quantize(q, rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        return repr(v)


def _cells_equal(g: Any, p: Any, col_type: str, rule: dict) -> bool:
    """两格是否相等：_IGNORED 任一则等；数值列按 decimal 规则，其余精确等。"""
    if g is _IGNORED or p is _IGNORED:
        return True
    if g is _NULL or p is _NULL:
        return g is _NULL and p is _NULL
    if col_type in _NUMERIC_TYPES:
        mode = (rule or {}).get("mode", "exact")
        if mode == "round":
            places = int((rule or {}).get("places", 0))
            return _round_str(float(g), places) == _round_str(float(p), places)
        if mode == "tolerance":
            tol = float((rule or {}).get("tolerance", 0) or 0)
            return abs(float(g) - float(p)) <= tol
        # exact：整数/浮点统一按 float 比，容忍 1e-9 精度差
        return abs(float(g) - float(p)) < 1e-9
    return g == p


# ============================================================ 主比对

def _row_sort_key(row: list, name_to_idx: dict, order_by: list[dict]) -> tuple:
    """按 order_by 构造排序键（含方向与 NULLS FIRST/LAST）。"""
    key: list[tuple[int, Any]] = []
    for ob in order_by:
        idx = name_to_idx.get(ob.get("name", "").lower())
        v = row[idx] if idx is not None and idx < len(row) else _NULL
        isnull = v is _NULL or v is _IGNORED
        null_first = ob.get("nulls") == "first"
        null_rank = (0 if isnull else 1) if null_first else (1 if isnull else 0)
        val = 0 if isnull else v
        if ob.get("direction") == "desc":
            key.append((null_rank, _Inv(val)))
        else:
            key.append((null_rank, val))
    return tuple(key)


def _whole_row_key(row: list) -> tuple:
    """无 order_by 时按整行归一化值排序（NULL 排前）。"""
    out = []
    for v in row:
        if v is _NULL or v is _IGNORED:
            out.append((0, ""))
        else:
            out.append((1, v))
    return tuple(out)


def compare_results(expected: dict, compare_cfg: dict, pred_rows: list[dict],
                    ref_tz_name: str = "Asia/Shanghai", default_window: int = 200
                    ) -> dict:
    """SQL 结果比对（设计 §4.3）。

    Args:
        expected: 入库固化的 {columns:[{name,type}], rows:[[...]], row_count:int}
        compare_cfg: {columns, rows, values}
        pred_rows: 模型 SQL 执行结果，每行 dict（列名→值，保持 SELECT 顺序）
    Returns:
        {passed: bool, error_type: str, detail: str}
    """
    ref_tz = ZoneInfo(ref_tz_name)
    gold_cols = expected.get("columns") or []
    gold_raw = expected.get("rows") or []
    values_cfg = (compare_cfg.get("values") or {}) if isinstance(compare_cfg, dict) else {}
    rows_cfg = (compare_cfg.get("rows") or {}) if isinstance(compare_cfg, dict) else {}
    cols_cfg = (compare_cfg.get("columns") or {}) if isinstance(compare_cfg, dict) else {}
    ratio_cols = {c.lower() for c in (values_cfg.get("ratio_columns") or [])}

    # ── 0 行规则（§4.3 算法第 7 步）：先于列对齐，参考 0 行只校验模型行数 ──
    if len(gold_raw) == 0:
        return {"passed": len(pred_rows) == 0,
                "error_type": "" if len(pred_rows) == 0 else "business_misunderstood",
                "detail": "" if len(pred_rows) == 0 else f"参考 0 行，模型返回 {len(pred_rows)} 行"}

    # ── 列对齐（§4.3 组合规则）──
    match_by = cols_cfg.get("match_by", "position")
    allow_extra = bool(cols_cfg.get("allow_extra", False))
    pred_cols: list[str] = []
    if pred_rows:
        pred_cols = list(pred_rows[0].keys())
    gold_names = [str(c.get("name", "")) for c in gold_cols]
    name_to_idx = {n.lower(): i for i, n in enumerate(gold_names)}

    pred_idx_for_gold: list[int | None] = []
    for i, gname in enumerate(gold_names):
        if match_by == "name":
            found = next((j for j, pn in enumerate(pred_cols) if pn.lower() == gname.lower()), None)
            pred_idx_for_gold.append(found)
        else:
            pred_idx_for_gold.append(i if i < len(pred_cols) else None)
    # 缺参考列
    if any(pi is None for pi in pred_idx_for_gold):
        return {"passed": False, "error_type": "wrong_columns",
                "detail": f"模型结果缺列：参考列 {gold_names}，模型列 {pred_cols}"}
    # 多余列
    if not allow_extra and len(pred_cols) != len(gold_cols):
        return {"passed": False, "error_type": "wrong_columns",
                "detail": f"列数不符：参考 {len(gold_cols)} 列，模型 {len(pred_cols)} 列（参考 {gold_names}）"}
    if allow_extra and match_by != "name":
        return {"passed": False, "error_type": "wrong_columns",
                "detail": "allow_extra 仅允许配合 match_by=name"}

    # ── 归一化两侧矩阵（按 gold 列顺序）──
    def _norm_gold_row(raw_row: list) -> list:
        out = []
        for i, col in enumerate(gold_cols):
            val = raw_row[i] if i < len(raw_row) else None
            out.append(_norm_cell(val, col.get("type", "string"), col.get("name", ""),
                                  values_cfg, ref_tz, ratio_cols))
        return out

    def _norm_pred_row(raw_row: dict) -> list | None:
        out = []
        for i, col in enumerate(gold_cols):
            pidx = pred_idx_for_gold[i]
            val = raw_row.get(pred_cols[pidx]) if pidx is not None else None
            try:
                out.append(_norm_cell(val, col.get("type", "string"), col.get("name", ""),
                                      values_cfg, ref_tz, ratio_cols))
            except CannotConvert:
                return None  # 标记该行类型转换失败
        return out

    try:
        gold = [_norm_gold_row(r) for r in gold_raw]
    except CannotConvert as exc:
        return {"passed": False, "error_type": "wrong_columns",
                "detail": f"参考结果类型对齐失败：{exc}"}
    pred = []
    for r in pred_rows:
        nr = _norm_pred_row(r)
        if nr is None:
            return {"passed": False, "error_type": "wrong_columns",
                    "detail": "模型结果存在无法按参考列类型转换的值"}
        pred.append(nr)

    # ── 行规范行序 / 去重 / 截断（§4.3 算法第 3-5 步）──
    window = int(rows_cfg.get("window") or default_window)
    order_by = rows_cfg.get("order_by") or []
    order_sensitive = bool(rows_cfg.get("order_sensitive", False))
    ignore_dup = bool(rows_cfg.get("ignore_duplicates", False))

    def _stable_key(row: list) -> tuple:
        if order_by:
            return _row_sort_key(row, name_to_idx, order_by)
        return _whole_row_key(row)

    def _order_rows(rows: list) -> list:
        if len(rows) > window or not order_sensitive:
            return sorted(rows, key=_stable_key)
        return list(rows)

    try:
        gold = _order_rows(gold)
        pred = _order_rows(pred)
    except TypeError as exc:
        return {"passed": False, "error_type": "business_misunderstood",
                "detail": f"排序失败（列类型不可比）：{exc}"}

    def _dedup(rows: list) -> list:
        seen = set()
        out = []
        for r in rows:
            # 用值元组去重（_NULL/_IGNORED 各自恒定）
            val_key = tuple(("__NULL__" if v is _NULL else "__IGN__" if v is _IGNORED else v) for v in r)
            if val_key not in seen:
                seen.add(val_key)
                out.append(r)
        return out

    if ignore_dup:
        gold = _dedup(gold)
        pred = _dedup(pred)

    gold = gold[:window]
    pred = pred[:window]
    if len(gold) != len(pred):
        return {"passed": False, "error_type": "business_misunderstood",
                "detail": f"行数不等：参考 {len(gold)} 行（截断后），模型 {len(pred)} 行"}

    # ── 逐格比对 ──
    col_rules = [_decimal_rule(gold_names[i], values_cfg) for i in range(len(gold_cols))]
    col_types = [c.get("type", "string") for c in gold_cols]
    for ri, (gr, pr) in enumerate(zip(gold, pred, strict=True)):
        for ci in range(len(gold_cols)):
            if not _cells_equal(gr[ci], pr[ci], col_types[ci], col_rules[ci]):
                return {"passed": False, "error_type": "business_misunderstood",
                        "detail": f"第 {ri + 1} 行第 {ci + 1} 列（{gold_names[ci]}）值不一致："
                                  f"参考 {gr[ci]!r}，模型 {pr[ci]!r}"}
    return {"passed": True, "error_type": "", "detail": ""}


# ============================================================ 表召回率（§2.7，报告指标不判错）

# 表名 token；可选别名排除 SQL 关键字（避免 "a JOIN b" 把 JOIN 当别名吞掉）
_ALIAS = (r"(?:\s+(?:as\s+)?(?!on\b|join\b|left\b|right\b|full\b|inner\b|outer\b|cross\b|natural\b"
          r"|where\b|group\b|order\b|having\b|limit\b|union\b|set\b|using\b)[\w\"]+)?")
_TABLE_TOKEN_RE = re.compile(
    r"(?is)\b(?:from|join)\s+("
    r"[A-Za-z_\"][\w\".]*" + _ALIAS +
    r"(?:\s*,\s*[A-Za-z_\"][\w\".]*" + _ALIAS + r")*"
    r")")


def _leaf_table(token: str) -> str:
    """表名取叶子段（兼容 schema.table / db.schema.table 与引号包裹）。"""
    tok = token.strip().strip('"').strip()
    return tok.split(".")[-1].strip('"').lower() if tok else ""


def extract_sql_tables(sql: str) -> list[str]:
    """粗提 SQL 的 FROM/JOIN 表名叶子集合（含子查询内的 FROM；仅用于召回统计）。"""
    tables: list[str] = []
    for m in _TABLE_TOKEN_RE.finditer(sql or ""):
        for tok in m.group(1).split(","):
            words = tok.split()
            leaf = _leaf_table(words[0]) if words else ""
            if leaf and leaf not in ("select", "on", "join") and leaf not in tables:
                tables.append(leaf)
    return tables


def check_table_coverage(sqls: list[str], tables_used: list | None) -> dict | None:
    """表召回率：模型 SQL（全体候选）是否覆盖 tables_used 全部表。

    未配置 tables_used 返回 None（不统计）；返回 {recall, covered, missing, expected}。
    """
    expected = sorted({_leaf_table(str(t)) for t in (tables_used or []) if str(t).strip()})
    if not expected:
        return None
    covered: list[str] = []
    for sql in sqls or []:
        for t in extract_sql_tables(sql):
            if t not in covered:
                covered.append(t)
    missing = [t for t in expected if t not in covered]
    recall = round((len(expected) - len(missing)) / len(expected), 4)
    return {"recall": recall, "covered": covered, "missing": missing, "expected": expected}


# ============================================================ 文本题判定（§4.7）

def check_text(answer: str, text_cfg: dict) -> dict:
    """文本题机器初筛：must_not → must_mention；通过后需人工复核。

    Returns: {passed: bool, detail: str}
    """
    ans = (answer or "").strip()
    must_not = text_cfg.get("must_not") or []
    for pat in must_not:
        if pat and pat in ans:
            return {"passed": False, "detail": f"命中禁止项：{pat}"}
    must_mention = text_cfg.get("must_mention") or []
    missed = []
    for item in must_mention:
        # 每项可用 | 分隔同义词，命中任一即覆盖
        if not any(syn and syn in ans for syn in str(item).split("|")):
            missed.append(item)
    if missed:
        return {"passed": False, "detail": f"未覆盖要点：{missed}"}
    return {"passed": True, "detail": ""}
