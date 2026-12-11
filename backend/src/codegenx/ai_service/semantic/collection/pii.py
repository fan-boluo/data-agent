"""采集期 PII 启发式识别（《语义层设计》§4.2：is_pii 列卡与列策略联动）。

规则保守：仅字段名/注释命中明确关键词才判为敏感；结果为**候选**，
列权限策略默认关闭（enabled=false），须管理员确认后生效，不自动隐藏数据。
"""

from __future__ import annotations

import re

# 英文名/拼音/中文常见敏感字段词；用词边界避免 cart 误命中 card 之类
_NAME_PATTERN = re.compile(
    r"(?:^|_)(?:phone|mobile|tel|email|e_mail|id_card|idcard|passport|ssn|id_no|"
    r"bank_card|card_no|salary|birthday|address|real_name|customer_name|user_name|"
    r"emp_name|full_name|contact|wechat|openid)(?:$|_)",
    re.IGNORECASE,
)
_COMMENT_PATTERN = re.compile(r"身份证|手机号|手机号码|联系电话|邮箱|银行卡|真实姓名|出生日期|家庭住址|薪水|工资")


def detect_pii(name: str, comment: str = "") -> bool:
    """字段名或注释命中敏感词即返回 True；不匹配返回 False。"""
    return bool(_NAME_PATTERN.search(name or "") or _COMMENT_PATTERN.search(comment or ""))
