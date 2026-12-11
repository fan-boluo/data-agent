"""语义层就绪体检：按问数设计 §3 输出各数据源的 L0/L1/L2 等级与缺口。

用法（在 backend 目录执行）：
  # 全部数据源，输出 Markdown 到 stdout
  .venv/Scripts/python.exe scripts/readiness_report.py

  # 指定数据源名，写文件
  .venv/Scripts/python.exe scripts/readiness_report.py --datasource business --out readiness.md

只读，不写库。判定规则与 admin /readiness 完全一致（复用 readiness_service）。
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sqlalchemy import select

from codegenx.ai_service.semantic.readiness import readiness_service
from db.postgres.orm_session import session_scope
from db.postgres.tables import semantic as m

_LEVEL_MEANING = {
    "L0": "仅 raw SQL（元数据未就绪）",
    "L1": "可明细查询",
    "L2": "可聚合/分组/排序/星型 JOIN",
}


def _render(level: str, ovos: list[object]) -> str:  # noqa: ANN401 - 结构化 VO，运行时按属性读取
    lines = ["# 语义层就绪体检报告", ""]
    lines.append(f"> 数据源总览等级：**{level}**（{_LEVEL_MEANING.get(level, level)}）")
    lines.append("")
    for ovo in ovos:
        lines.append(f"## {ovo.datasource}")
        lines.append("")
        lines.append(f"- 最高等级：**{ovo.level}**（{_LEVEL_MEANING.get(ovo.level, ovo.level)}）")
        lines.append(f"- schema 数：{len(ovo.schemas)}")
        lines.append("")
        if not ovo.schemas:
            lines.append("未采集任何 schema，先触发采集。")
            lines.append("")
            continue
        for s in ovo.schemas:
            lines.append(f"### {s.schema_name} — {s.level}")
            lines.append("")
            lines.append(
                f"表 {s.table_verified}/{s.table_total} verified · "
                f"列 role 已标注 {s.column_annotated}/{s.column_total} · "
                f"verified 指标：{s.verified_metric or '无'} · "
                f"关系边 verified：{'是' if s.relation_verified else '否'}"
            )
            lines.append("")
            for c in s.checks:
                mark = "x" if c.passed else " "
                lines.append(f"- [{mark}] {c.name}：{c.detail}")
            if s.gaps:
                lines.append("")
                lines.append("**缺口（达成 L2 待办）**：")
                lines.append("")
                for gap in s.gaps:
                    lines.append(f"1. {gap}")
            lines.append("")
    return "\n".join(lines)


async def _run(args: argparse.Namespace) -> int:
    async with session_scope() as db:
        rows = (await db.execute(select(m.MetaDatasource.id, m.MetaDatasource.name))).all()
        targets = [(int(r.id), r.name) for r in rows if not args.datasource or r.name == args.datasource]
    if args.datasource and not targets:
        print(f"数据源「{args.datasource}」未登记")
        return 2

    ovos = [await readiness_service.evaluate_datasource(ds_id) for ds_id, _ in targets]
    top = max((o.level for o in ovos), key=lambda x: ["L0", "L1", "L2"].index(x)) if ovos else "L0"
    report = _render(top, ovos)
    if args.out:
        Path(args.out).write_text(report, encoding="utf-8")
        print(f"已写入 {args.out}")
    else:
        print(report)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="输出语义层就绪体检报告（Markdown）")
    parser.add_argument("--datasource", default="", help="数据源名（如 business），默认全部")
    parser.add_argument("--out", default="", help="输出文件；默认打印到 stdout")
    return asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
