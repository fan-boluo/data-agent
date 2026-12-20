"""B6 库上端到端走查：query_metric 全链路（编译→门禁→权限→执行→G12）。

用法：.venv/Scripts/python.exe scripts/e2e_b6_walkthrough.py
前置：指标已 verified、行权限策略已配置（user_0003 = 华东销售，branch 1-4）。
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from codegenx.ai_service.tools import metric as metric_tool  # noqa: E402
from codegenx.ai_service.tools.base import ToolSession  # noqa: E402

USER_ID = "user_0003"
DATASOURCE = "business.car_biz"


async def _fake_load(params: dict[str, Any]) -> ToolSession:
    return ToolSession(session_id="e2e-walkthrough", user_id=USER_ID, current_ds=DATASOURCE)


async def run_case(tool: metric_tool.QueryMetricTool, title: str, intent: dict[str, Any]) -> None:
    print(f"\n===== {title} =====")
    result = await tool.execute({"intent": intent, "datasource": DATASOURCE})
    print("success:", result.success)
    print(result.data or result.message or "")
    if result.extras:
        for key in ("contract_id", "row_count", "tables", "sanity_violations"):
            if key in result.extras:
                print(f"{key}: {result.extras[key]}")


async def main() -> None:
    # 会话桩：user_0003（华东销售，branch 1-4）；patch 类方法覆盖所有引用点
    ToolSession.load = staticmethod(_fake_load)  # type: ignore[method-assign]

    tool = metric_tool.QueryMetricTool()

    await run_case(
        tool,
        "用例1 基础指标+本表维度+行权限",
        {
            "metrics": ["rentable_vehicle_cnt"],
            "dimensions": ["branch_id"],
            "order": [{"field": "branch_id", "dir": "asc"}],
        },
    )

    # ── B7 追问走查：基线 = 用例1（会话 e2e-walkthrough 最近 compiled）──
    await run_case(
        tool,
        "用例1b 追问-槽位继承（只传 filters，其余继承用例1）",
        {"filters": [{"field": "branch_id", "op": "=", "values": [1]}]},
    )
    await run_case(
        tool,
        "用例1c 追问-结果操作复用（空 patch，应命中复用分支且数字与用例1一致）",
        {},
    )

    await run_case(
        tool,
        "用例2 派生比率+跨表维度（car_info.brand）",
        {
            "metrics": ["current_rentable_rate"],
            "dimensions": ["branch_id", "brand"],
            "limit": 5,
        },
    )

    await run_case(
        tool,
        "用例5 显式时间区间（种子数据 2026-08）",
        {
            "metrics": ["rentable_vehicle_cnt"],
            "dimensions": ["branch_id"],
            "time": {"start": "2026-08-01", "end": "2026-09-01"},
            "order": [{"field": "branch_id", "dir": "asc"}],
        },
    )

    await run_case(
        tool,
        "用例6 派生比率+跨表维度（同区间）",
        {
            "metrics": ["current_rentable_rate"],
            "dimensions": ["brand"],
            "time": {"start": "2026-08-01", "end": "2026-09-01"},
        },
    )

    await run_case(
        tool,
        "用例3 未登记指标（结构化拒绝）",
        {"metrics": ["不存在的指标"], "dimensions": ["branch_id"]},
    )

    await run_case(
        tool,
        "用例4 拒答路径：语义层未登记指标名",
        {"metrics": ["finance_contract_amount"], "dimensions": ["branch_id"]},
    )


if __name__ == "__main__":
    asyncio.run(main())
