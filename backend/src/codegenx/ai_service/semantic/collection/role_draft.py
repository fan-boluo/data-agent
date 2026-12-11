"""列角色离线草拟规则（《语义层设计》§4 onboarding：role/default_agg 草拟为 draft）。

纯规则、零外部依赖、可复现：按列名/注释/类型/样本值推断 dimension/measure/time/key
与度量列默认聚合，并给出推断依据。结果为**草拟**，只写入 role=unknown 的列，
管理员须在 admin 页复核；不覆盖任何人工已填标注。

规则优先级：时间 > 主键 > 度量 > 维度；均不命中保留 unknown（宁缺勿滥）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# 审计字段：记录自身的创建/更新时间或操作人，不是业务时间维度，一律跳过草拟
_AUDIT_NAME = re.compile(
    r"(?:^|_)(?:create|created|insert|inserted|update|updated|modify|modified|change|changed)"
    r"(?:_(?:time|date|at|on|by|user|user_id|staff|staff_id))?(?:$|_)|"
    r"(?:^|_)(?:creator|updater)(?:$|_)",
    re.IGNORECASE,
)

# 时间：字段名以时间词**结尾**（避免 day_rent_price 中间含 day 被误判）
_TIME_NAME = re.compile(r"(?:^|_)(?:time|date|timestamp|year|month|day|ts)$", re.IGNORECASE)
_TIME_COMMENT = re.compile(r"时间|日期|年份|年款|起保日|终保日|到期日", re.IGNORECASE)

# 主键/业务键：id / 编号 / vin / 保单号 类
_KEY_NAME = re.compile(r"(?:^|_)(?:id|_id)$|_id(?:_|$)|(?:^|_)(?:no|code|vin|uuid)(?:$|_)", re.IGNORECASE)
_KEY_COMMENT = re.compile(r"(?:唯一|业务)?(?:主键|编号|唯一编号|保单号|报案号|车架号|VIN)", re.IGNORECASE)

# 度量：金额/数量/价格/里程/估值等数值
_MEASURE_NAME = re.compile(
    r"(?:^|_)(?:amount|price|value|qty|quantity|count|num|number|total|sum|mileage|premium|"
    r"interest|principal|salary|fee|cost|loss|balance|days|amount)(?:$|_)|"
    r"_(?:amount|price|value|qty|count|num|total|days)$",
    re.IGNORECASE,
)
_MEASURE_COMMENT = re.compile(
    r"金额|价格|估值|里程|保费|利息|本金|总额|数量|次数|天数|赔偿|赔付|定损|租金|费用|工资", re.IGNORECASE
)
_NUMERIC_TYPE = re.compile(r"^(?:smallint|integer|bigint|numeric|decimal|real|double|float|money)", re.IGNORECASE)

# 布尔标志 / 类型 / 状态：维度（is_/has_ 前缀即可，其余需词边界）
_DIM_NAME = re.compile(
    r"(?:^is_|^has_|_is_|_has_)|(?:^|_)(?:type|status|state|grade|brand|color|model|city|district|energy|ownership|category|flag)(?:$|_)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Draft:
    role: str  # dimension/measure/time/key/unknown
    default_agg: str  # SUM/AVG/COUNT_DISTINCT/''（仅 measure 有值）
    reason: str  # 面向审核人的推断依据


def is_audit_column(name: str) -> bool:
    """是否记录审计字段（create_time/update_time/created_at/updated_by 等）。"""
    return bool(_AUDIT_NAME.search(name or ""))


def draft_column_role(name: str, comment: str = "", data_type: str = "") -> Draft:
    """纯函数：按列名/注释/类型推断列角色与默认聚合，unknown 表示无把握、跳过写入。"""
    name = name or ""
    comment = comment or ""
    data_type = data_type or ""
    is_numeric = bool(_NUMERIC_TYPE.match(data_type))

    # 审计字段先排除：注释写“记录更新时间”也不作为业务时间
    if is_audit_column(name):
        return Draft("unknown", "", f"审计字段（{name}），非业务时间/维度，保留人工判断")

    # 时间优先（以时间词结尾；day_rent_price 这类"日租金"不因 day 开头误判）
    if _TIME_NAME.search(name) or _TIME_COMMENT.search(comment):
        return Draft("time", "", f"列名/注释命中时间语义（{name}，{comment[:20]}）")

    # 主键：id/编号/vin，但度量型 *_amount 优先归 measure（如 total_amount 非 key）
    if (not is_numeric or not _MEASURE_NAME.search(name)) and (_KEY_NAME.search(name) or _KEY_COMMENT.search(comment)):
        return Draft("key", "COUNT_DISTINCT", f"列名/注释命中业务键（{name}）")

    # 度量：数值类型 + 金额/数量语义
    if is_numeric and (_MEASURE_NAME.search(name) or _MEASURE_COMMENT.search(comment)):
        agg = "AVG" if re.search(r"price|value|mileage|rate", name, re.IGNORECASE) else "SUM"
        return Draft("measure", agg, f"数值列命中度量语义（{data_type}，{comment[:20]}）")

    # 维度：类型/状态/布尔标志/品牌等枚举语义
    if _DIM_NAME.search(name) or (not is_numeric and comment and ("：" in comment or ":" in comment)):
        return Draft("dimension", "", f"枚举/标志语义（{name}，{comment[:20]}）")

    return Draft("unknown", "", "规则未命中，保留人工判断")
