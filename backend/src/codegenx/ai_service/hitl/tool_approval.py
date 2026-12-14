from dataclasses import dataclass, field
from typing import Any

@dataclass
class RiskAssessment:
    """一次工具调用的风险判定结果（展示给审批人）。"""

    level: str  # high / medium
    reasons: list[str]
    title: str
    sql: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)

    def to_payload(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "reasons": list(self.reasons),
            "title": self.title,
            "sql": self.sql,
            "arguments": self.arguments,
        }
