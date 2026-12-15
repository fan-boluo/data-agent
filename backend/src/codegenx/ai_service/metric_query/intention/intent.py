"""Intent 模型（模型输出，逻辑层）：只允许逻辑名与受控枚举，出现表名/表达式即拒绝。

设计对应 docs/问答设计.md §2.1：
  - 操作符、时间预设、intent 类型、对比类型、时间粒度均为白名单；
  - reject_unsafe_literals 扫描所有字符串，命中注入特征或 SQL 关键字即抛 E_UNSAFE_SQL；
  - 逻辑名仅允许字母数字下划线汉字点与空格，禁止引号。
"""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from pydantic.alias_generators import to_camel

from codegenx.ai_service.metric_query.constants import ErrorCode, QAError

# ── 白名单 ────────────────────────────────────────────────
OPERATORS = frozenset(
    {
        "eq",
        "ne",
        "gt",
        "gte",
        "lt",
        "lte",
        "in",
        "not_in",
        "between",
        "like",
        "not_like",
        "is_null",
        "is_not_null",
    }
)

# 符号写法统一归一为逻辑操作符
_OP_ALIASES = {
    "=": "eq",
    "==": "eq",
    "!=": "ne",
    "<>": "ne",
    ">": "gt",
    ">=": "gte",
    "<": "lt",
    "<=": "lte",
    "isnull": "is_null",
    "is not null": "is_not_null",
}

PRESETS = frozenset(
    {
        "today",
        "yesterday",
        "this_week",
        "last_week",
        "this_month",
        "last_month",
        "this_quarter",
        "last_quarter",
        "this_year",
        "last_year",
        "mtd",
        "ytd",
        "last_7d",
        "last_30d",
    }
)

INTENT_TYPES = frozenset({"query", "compare", "followup"})
COMPARE_TYPES = frozenset({"yoy", "mom", "wow"})
GRAINS = frozenset({"day", "week", "month", "quarter", "year"})
BASES = frozenset({"natural", "rolling"})

# 注入特征与 SQL 关键字
_UNSAFE_TOKENS = (";", "--", "/*", "*/")
_SQL_KEYWORD_RE = re.compile(
    r"\b(select|from|join|where|insert|update|delete|drop|alter|union|create)\b",
    re.IGNORECASE,
)
# 逻辑名：字母/数字/下划线/汉字/点/空格
_NAME_RE = re.compile(r"^[A-Za-z0-9_\u4e00-\u9fff. ]+$")


def _normalize_op(raw: Any) -> str:
    value = str(raw or "eq").strip().lower()
    value = _OP_ALIASES.get(value, value)
    if value not in OPERATORS:
        raise ValueError(f"不支持的操作符: {raw}")
    return value


def _check_name(raw: Any, field: str) -> str:
    value = str(raw or "").strip()
    if not value:
        raise ValueError(f"{field} 不能为空")
    if not _NAME_RE.match(value):
        raise ValueError(f"{field} 含非法字符（仅允许字母数字下划线汉字点与空格，禁止引号）")
    return value


def _iter_strings(value: Any):
    """递归遍历任意 JSON 结构中的字符串（跳过 dict 键名）。"""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _iter_strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _iter_strings(item)


class IntentBase(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="forbid",  # 未声明字段一律拒绝（防止自由表达式绕过语义层）
    )


class TimeSpec(IntentBase):
    """时间槽位：preset 与 start/end 二选一，其余为口径补充。"""

    preset: str = ""
    start: str = ""
    end: str = ""
    basis: str = ""  # natural / rolling；空=平台默认
    grain: str = ""  # day/week/month/quarter/year
    timezone: str = ""  # IANA 时区名；空=平台默认

    @field_validator("preset")
    @classmethod
    def _v_preset(cls, v: str) -> str:
        value = str(v or "").strip().lower()
        if value and value not in PRESETS:
            raise ValueError(f"不支持的时间预设: {v}")
        return value

    @field_validator("basis")
    @classmethod
    def _v_basis(cls, v: str) -> str:
        value = str(v or "").strip().lower()
        if value and value not in BASES:
            raise ValueError(f"不支持的口径 basis: {v}")
        return value

    @field_validator("grain")
    @classmethod
    def _v_grain(cls, v: str) -> str:
        value = str(v or "").strip().lower()
        if value and value not in GRAINS:
            raise ValueError(f"不支持的时间粒度: {v}")
        return value


class FilterSpec(IntentBase):
    field: str
    op: str = "eq"
    values: list[Any] = Field(default_factory=list)

    @field_validator("field")
    @classmethod
    def _v_field(cls, v: str) -> str:
        return _check_name(v, "过滤字段")

    @field_validator("op")
    @classmethod
    def _v_op(cls, v: str) -> str:
        return _normalize_op(v)

    @field_validator("values", mode="before")
    @classmethod
    def _v_values(cls, v: Any) -> list[Any]:
        if v is None:
            return []
        if isinstance(v, (list, tuple)):
            return list(v)
        return [v]

    @field_validator("values")
    @classmethod
    def _v_scalar_only(cls, v: list[Any]) -> list[Any]:
        for item in v:
            if isinstance(item, (dict, list, tuple)):
                raise ValueError("过滤值只允许标量")
        return v


class OrderSpec(IntentBase):
    field: str
    dir: str = "asc"

    @field_validator("field")
    @classmethod
    def _v_field(cls, v: str) -> str:
        return _check_name(v, "排序字段")

    @field_validator("dir")
    @classmethod
    def _v_dir(cls, v: str) -> str:
        value = str(v or "asc").strip().lower()
        if value not in ("asc", "desc"):
            raise ValueError(f"排序方向只允许 asc/desc: {v}")
        return value


# HAVING 受限模板：仅允许对聚合结果做六种比较，值必须是数值字面量
HAVING_OPS = frozenset({"eq", "ne", "gt", "gte", "lt", "lte"})


class HavingSpec(IntentBase):
    """对查询中已声明指标的聚合结果做阈值过滤（设计：不开放 HAVING 自由条件）。"""

    metric: str
    op: str = "gt"
    value: float

    @field_validator("metric")
    @classmethod
    def _v_metric(cls, v: str) -> str:
        return _check_name(v, "HAVING 指标名")

    @field_validator("op")
    @classmethod
    def _v_op(cls, v: str) -> str:
        return _normalize_op(v)

    @field_validator("op")
    @classmethod
    def _v_having_op(cls, v: str) -> str:
        if v not in HAVING_OPS:
            raise ValueError(f"HAVING 仅支持比较算子: {v}")
        return v

    @field_validator("value", mode="before")
    @classmethod
    def _v_value(cls, v: Any) -> Any:
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ValueError("HAVING 阈值必须是数值字面量")
        return v


class MetricRef(IntentBase):
    """指标对齐证据（由 resolve_metrics 工具产出，agent 回填 intent）。

    仅作加速与审计：G2 门禁独立复核 name→卡片，证据 id 不一致即拒绝；
    缺字段一律宽松放行（拒绝会阻断 agent，复核兜底才是安全边界）。
    """

    name: str
    id: int = 0
    via: str = ""  # alias / hybrid
    clarified: bool = False

    @field_validator("name")
    @classmethod
    def _v_name(cls, v: str) -> str:
        return _check_name(v, "指标证据名")

    @field_validator("via")
    @classmethod
    def _v_via(cls, v: str) -> str:
        value = str(v or "").strip().lower()
        if value and value not in ("alias", "hybrid"):
            raise ValueError(f"不支持的指标命中通道: {v}")
        return value


class QueryIntent(IntentBase):
    """六元组意图：指标 / 维度 / 时间 / 过滤 / 排序 / limit，外加明细列、对比与派生。"""

    intent_type: str = "query"
    metrics: list[str] = Field(default_factory=list)
    dimensions: list[str] = Field(default_factory=list)
    # 明细选列（逻辑名）：仅在无指标时生效，走明细分支
    fields: list[str] = Field(default_factory=list)
    time: TimeSpec | None = None
    filters: list[FilterSpec] = Field(default_factory=list)
    order: list[OrderSpec] = Field(default_factory=list)
    limit: int = 0
    compare: str = ""
    derived: list[str] = Field(default_factory=list)
    # HAVING 受限模板：对聚合结果的阈值比较（G9 校验 metric 须在查询指标中）
    having: list[HavingSpec] = Field(default_factory=list)
    # 指标对齐证据（resolve_metrics 产出；可选，G2 独立复核，不豁免任何校验）
    metric_refs: list[MetricRef] = Field(default_factory=list)

    @field_validator("intent_type")
    @classmethod
    def _v_intent_type(cls, v: str) -> str:
        value = str(v or "query").strip().lower()
        if value not in INTENT_TYPES:
            raise ValueError(f"不支持的 intent_type: {v}")
        return value

    @field_validator("metrics", "derived")
    @classmethod
    def _v_metric_names(cls, v: list[str]) -> list[str]:
        return [_check_name(item, "指标名") for item in (v or [])]

    @field_validator("dimensions")
    @classmethod
    def _v_dim_names(cls, v: list[str]) -> list[str]:
        return [_check_name(item, "维度名") for item in (v or [])]

    @field_validator("fields")
    @classmethod
    def _v_field_names(cls, v: list[str]) -> list[str]:
        return [_check_name(item, "明细字段") for item in (v or [])]

    @field_validator("compare")
    @classmethod
    def _v_compare(cls, v: str) -> str:
        value = str(v or "").strip().lower()
        if value and value not in COMPARE_TYPES:
            raise ValueError(f"不支持的对比类型: {v}")
        return value

    @model_validator(mode="after")
    def _v_compare_scope(self) -> QueryIntent:
        if self.compare and self.intent_type != "compare":
            raise ValueError("compare 仅在 intent_type=compare 时允许")
        if self.intent_type == "compare" and not self.compare:
            raise ValueError("intent_type=compare 必须声明 compare（yoy/mom/wow）")
        return self

    def check_completeness(self) -> None:
        """入口完整性校验（G1 前置）：必填槽位与取值合法性，parse 之后立即调用。

        与门禁 G1 同规则；在工具入口提前执行，问题早暴露早返回，
        不必等编译链路才失败。不通过抛 QAError。
        """
        if not self.metrics and not self.fields:
            raise QAError(
                ErrorCode.E_INTENT_INCOMPLETE,
                "至少需要一个指标，或至少一个明细列",
                hint="请补充 metrics 或 fields",
            )
        if self.limit < 0:
            raise QAError(ErrorCode.E_INTENT_INCOMPLETE, "limit 不能为负数")
        if self.compare and not self.metrics:
            raise QAError(
                ErrorCode.E_INTENT_INCOMPLETE,
                "同环比对比必须包含指标",
                hint="明细查询不支持 compare",
            )

    def reject_unsafe_literals(self) -> None:
        """全字段字符串扫描：命中注入特征或 SQL 关键字即拒绝（§2.1 硬约束）。"""
        for text in _iter_strings(self.model_dump()):
            if any(token in text for token in _UNSAFE_TOKENS):
                raise QAError(
                    ErrorCode.E_UNSAFE_SQL,
                    f"intent 含注入特征: {text!r}",
                    hint="只允许填逻辑名与受控值，禁止写 SQL 片段",
                )
            if _SQL_KEYWORD_RE.search(text):
                raise QAError(
                    ErrorCode.E_UNSAFE_SQL,
                    f"intent 含 SQL 关键字: {text!r}",
                    hint="intent 不允许携带 SQL 关键字或物理对象名",
                )

    @classmethod
    def parse(cls, payload: Any) -> QueryIntent:
        """把工具入参转为 intent；非法字段统一转 QAError。"""
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except json.JSONDecodeError as exc:
                raise QAError(ErrorCode.E_INTENT_INCOMPLETE, f"intent 不是合法 JSON: {exc}") from exc
        if not isinstance(payload, dict):
            raise QAError(ErrorCode.E_INTENT_INCOMPLETE, "intent 必须是对象")

        try:
            intent = cls.model_validate(payload)
        except ValidationError as exc:
            first = exc.errors()[0] if exc.errors() else {}
            if first.get("type") == "extra_forbidden":
                # 未声明字段通常是模型试图塞表达式/表名
                raise QAError(
                    ErrorCode.E_UNSAFE_SQL,
                    f"intent 含未定义字段: {first.get('loc', ('',))[-1]}",
                    hint="禁止在 intent 中携带自由表达式、表名或物理列名",
                ) from exc
            raise QAError(
                ErrorCode.E_INTENT_INCOMPLETE,
                f"intent 字段非法: {first.get('msg', str(exc))}",
            ) from exc
        intent.reject_unsafe_literals()
        return intent
