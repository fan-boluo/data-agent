"""指标查询用例的结果对象（工具壳据此组装 ToolResult，不外泄内部结构）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from codegenx.ai_service.metric_query.constants import QAError
from codegenx.ai_service.metric_query.verify.sanity import SanityReport


@dataclass
class CompileResult:
    """编译用例结果：成功携契约与 SQL，失败携 QAError 与留痕 contract_id。"""

    ok: bool
    disabled: bool = False
    disabled_message: str = ""  # disabled 时的可读原因（qa 未启用），供工具层透出
    contract_id: int = 0
    status: str = ""
    sql: str = ""
    limit: int = 0
    tables: list[str] = field(default_factory=list)
    time_range: dict[str, Any] | None = None
    gate_report: list[Any] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    fingerprint: str = ""
    metrics_count: int = 0
    dimensions_count: int = 0
    # 数据集身份（db.schema 全名）+ resolved 指标名序，供工具层推导 G12 列口径
    datasource: str = ""
    datasource_id: int = 0
    metric_names: list[str] = field(default_factory=list)
    # B7 追问预留字段（链路未接线，当前恒为默认值）；followup_notes 为继承/覆盖审计
    reused_contract_id: int = 0
    followup_notes: list[str] = field(default_factory=list)
    # G12/C1 列口径声明（{指标名: 卡片投影}）：编译期随快照一次带出，工具层零二次加载
    card_info: dict[str, dict[str, Any]] = field(default_factory=dict)
    error: QAError | None = None


@dataclass
class ExecuteResult:
    """执行用例结果：成功携行数据与指纹；失败携结构化 error（message 为其可读形态）。"""

    ok: bool
    message: str = ""
    rows: list[dict[str, Any]] = field(default_factory=list)
    row_count: int = 0
    fingerprint: str = ""
    contract_fingerprint: str = ""
    contract_id: int = 0
    sanity: SanityReport | None = None  # G12 数值合理性：violations 阻断 / annotations 提示
    # B7 截断（LIMIT n+1 探测）：truncated 时 rows 只含前 limit 行，其余聚合进 other_bucket
    truncated: bool = False
    other_bucket: dict[str, Any] = field(default_factory=dict)
    total_groups: int | None = None
    full_row_count: int = 0  # 截断前的实际取回行数（≤ limit+1）
    # C1 验算器：行内公式复算结论 + claim 平台复算结论 + 是否触发过打回重算
    derived_check: SanityReport | None = None
    claims: list[dict[str, Any]] = field(default_factory=list)
    retried: bool = False
    error: QAError | None = None


@dataclass
class QueryMetricOutcome:
    """问数一步用例结果：编译 + 执行的合并视图，工具壳据此组装 ToolResult。"""

    ok: bool = False
    disabled: bool = False
    disabled_message: str = ""
    compile: CompileResult | None = None
    execution: ExecuteResult | None = None
    error: QAError | None = None
