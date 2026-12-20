"""契约编译子包：ResolvedQuery → SQL + 契约载荷（compiler）与派生指标公式树（formula）。

纯函数、无 I/O；输入由 gate.resolve_query 产出，语义取数一律在门禁阶段经 lookup 完成。
"""
