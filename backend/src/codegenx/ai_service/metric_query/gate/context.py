"""门禁运行上下文与报告：GateContext / GateReport / GateResult。

解析门禁（gate/*.py）使用的上下文与报告数据结构。
权限环境（row_scope / column_policy / permission_version）由 resolve_query 解析后注入。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class GateResult:
    name: str
    passed: bool
    code: str = ""
    message: str = ""


@dataclass
class GateReport:
    """每条门禁的通过情况；失败门禁携带错误码与原因。"""

    items: list[GateResult] = field(default_factory=list)

    def add(self, name: str, passed: bool, code: str = "", message: str = "") -> None:
        self.items.append(GateResult(name, bool(passed), code, message))

    @property
    def passed(self) -> bool:
        return bool(self.items) and all(item.passed for item in self.items)

    def to_list(self) -> list[dict]:
        return [asdict(item) for item in self.items]


@dataclass
class GateContext:
    """门禁运行上下文：上限参数、默认口径与权限环境。

    数据源身份一律取自 SemanticLookup（与语义层取数同源），不在此重复携带。
    row_scope / column_policy / permission_version 由 resolve_query 解析权限后
    显式注入；未注入时跳过权限相关检查（供无权限环境的纯门禁测试使用），
    不隐式读取全局状态。
    """

    schema: str = ""
    default_limit: int = 100
    max_limit: int = 1000
    timezone: str = "Asia/Shanghai"
    default_basis: str = "natural"
    default_preset: str = "last_30d"
    max_join_hops: int = 3
    # G4 数据就绪：查询结束日超出最新数据日的容忍天数（当天/隔天可容忍）
    freshness_tolerance_days: int = 1
    # G8 权限环境：RowScopePlan / ColumnPolicyResolution，鸭子类型注入避免循环依赖
    row_scope: Any = None
    column_policy: Any = None
    permission_version: str = ""


@dataclass(frozen=True)
class QueryResolution:
    """resolve_query 的产物：已注入权限环境的解析结果 + 门禁报告 + 编译期权限环境。

    permission_env 供编译后三道闸 T1 复核 required 表覆盖（鸭子类型，避免对语义层的
    模块级依赖）。
    """

    resolved: Any
    report: GateReport
    permission_env: Any

