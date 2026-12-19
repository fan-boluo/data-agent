"""列级权限解析：meta_column_policy → hidden 集合 / masked 规则映射。

B3 消费方是 gates 与 compiler：
  - hidden 列不进 G2 的语义匹配结果（E_PERMISSION_DENIED），自然不进 Scan 与模型上下文；
  - masked 列在输出列按 hash/truncate/null 渲染（沿源字段传播，别名无法规避）；
  - 版本取命中策略的 updated_at，与行权限版本合并进编译指纹。

本模块为纯数据结构 + 只读查询，不写库。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

ColumnKey = tuple[str, str, str]  # (schema, table, column)


def column_key(schema: str, table: str, column: str) -> ColumnKey:
    return (str(schema or ""), str(table or ""), str(column or ""))


@dataclass(frozen=True)
class ColumnPolicyResolution:
    """一次列权限解析结果。masked 的 value 为 mask_rule（hash/truncate/null）。"""

    hidden: frozenset[ColumnKey] = field(default_factory=frozenset)
    masked: dict[ColumnKey, str] = field(default_factory=dict)
    permission_version: str = ""

    def is_hidden(self, schema: str, table: str, column: str) -> bool:
        return column_key(schema, table, column) in self.hidden

    def rule_for(self, schema: str, table: str, column: str) -> str:
        return self.masked.get(column_key(schema, table, column), "")

    def to_dict(self) -> dict[str, Any]:
        """稳定序列化：键排序后进指纹，顺序不影响结果。"""
        return {
            "hidden": [list(k) for k in sorted(self.hidden)],
            "masked": [
                [*k, str(rule)]
                for k, rule in sorted(self.masked.items(), key=lambda item: item[0])
            ],
            "version": self.permission_version,
        }


EMPTY_COLUMN_POLICY = ColumnPolicyResolution()
