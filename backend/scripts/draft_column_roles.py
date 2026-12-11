"""列角色离线草拟：为 role=unknown 的列规则推断 role/default_agg，输出待审清单。

用法（在 backend 目录执行）：
  # 先预览，不写库
  .venv/Scripts/python.exe scripts/draft_column_roles.py --datasource business --schema car_biz --dry-run

  # 正式写入草拟（只填 role=unknown 的列；default_agg 仅在为空时填），并导出待审清单
  .venv/Scripts/python.exe scripts/draft_column_roles.py --datasource business --schema car_biz --out role_draft.md

设计约束：
  - 只写 role=unknown 的列，绝不覆盖人工已标注（key/dimension/measure/time）；
  - synonyms/value_domain 不自动写（同义词/枚举需人工定性，避免噪声）；
  - default_agg 仅当为空时按度量规则填，已填不动；
  - 结果为**草拟**，管理员须在 admin 页复核；
  - 规则纯函数见 collection/role_draft.py，可单测、可复现、不依赖 LLM。
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import sqlalchemy as sa
from sqlalchemy import select

from codegenx.ai_service.semantic.collection.role_draft import Draft, draft_column_role
from db.postgres.orm_session import session_scope
from db.postgres.tables import semantic as m


async def _collect(datasource: str, schema: str) -> list[tuple[int, str, str, str, str, str]]:
    """返回 (column_id, schema, table, column, data_type, comment)，仅 role=unknown。"""
    async with session_scope() as db:
        stmt = (
            select(
                m.MetaColumn.id,
                m.MetaSchema.name.label("schema_name"),
                m.MetaTable.name.label("table_name"),
                m.MetaColumn.name.label("column_name"),
                m.MetaColumn.data_type,
                m.MetaColumn.comment,
            )
            .join(m.MetaTable, m.MetaTable.id == m.MetaColumn.table_id)
            .join(m.MetaSchema, m.MetaSchema.id == m.MetaTable.schema_id)
            .join(m.MetaDatasource, m.MetaDatasource.id == m.MetaSchema.datasource_id)
            .where(m.MetaDatasource.name == datasource, m.MetaColumn.role == "unknown")
            .order_by(m.MetaSchema.name, m.MetaTable.name, m.MetaColumn.ordinal)
        )
        if schema:
            stmt = stmt.where(m.MetaSchema.name == schema)
        return [(int(r.id), r.schema_name, r.table_name, r.column_name, r.data_type, r.comment) for r in await db.execute(stmt)]


async def _write_updates(updates: list[tuple[int, Draft]]) -> int:
    """只写 role=unknown 的行；default_agg 字段由 SQL CASE 仅在空时填。"""
    if not updates:
        return 0
    async with session_scope() as db:
        for col_id, draft in updates:
            values: dict[str, object] = {"role": draft.role, "updated_at": sa.func.now()}
            if draft.default_agg:
                values["default_agg"] = sa.case((m.MetaColumn.default_agg.is_(None), draft.default_agg), else_=m.MetaColumn.default_agg)
            await db.execute(sa.update(m.MetaColumn).where(m.MetaColumn.id == col_id).values(**values))
    return len(updates)


def _render(
    datasource: str, schema: str, drafts: list[tuple[str, str, str, str, Draft]], written: bool
) -> str:
    hit = [d for d in drafts if d[4].role != "unknown"]
    lines = [
        "# 列角色草拟清单（待审核）",
        "",
        f"> 数据源 {datasource} · schema {schema or '全部'} · 命中 {len(hit)}/{len(drafts)} 列 · "
        f"{'已写入草拟' if written else 'DRY-RUN 未写库'}",
        "",
        "规则草拟，**须管理员在 admin 页复核**；只填 role=unknown 的列，人工标注不受影响。",
        "",
        "| 表.列 | 类型 | 草拟 role | default_agg | 依据 |",
        "|---|---|---|---|---|",
    ]
    for tbl, col, dtype, _comment, draft in drafts:
        role = draft.role if draft.role != "unknown" else "—（跳过）"
        lines.append(f"| {tbl}.{col} | {dtype} | {role} | {draft.default_agg or '—'} | {draft.reason} |")
    lines.append("")
    return "\n".join(lines)


async def _run(args: argparse.Namespace) -> int:
    rows = await _collect(args.datasource, args.schema)
    if not rows:
        print("无 role=unknown 的列（或数据源/schema 不存在）")
        return 0

    drafts: list[tuple[str, str, str, str, Draft]] = []
    updates: list[tuple[int, Draft]] = []
    for col_id, schema_name, table_name, col_name, dtype, comment in rows:
        draft = draft_column_role(col_name, comment, dtype)
        drafts.append((f"{schema_name}.{table_name}", col_name, dtype, comment, draft))
        if draft.role != "unknown":
            updates.append((col_id, draft))

    written = False
    if not args.dry_run:
        count = await _write_updates(updates)
        print(f"已写入草拟 {count} 列（仅 role=unknown 的行）")
        written = True
    else:
        print(f"DRY-RUN：草拟命中 {len(updates)}/{len(rows)} 列，未写库")

    report = _render(args.datasource, args.schema, drafts, written)
    if args.out:
        Path(args.out).write_text(report, encoding="utf-8")
        print(f"待审清单已写入 {args.out}")
    else:
        print(report)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="列角色离线草拟（规则 + 待审清单）")
    parser.add_argument("--datasource", default="business", help="数据源名（默认 business）")
    parser.add_argument("--schema", default="car_biz", help="schema 名（默认 car_biz；空串表示全部）")
    parser.add_argument("--dry-run", action="store_true", help="只预览不写库")
    parser.add_argument("--out", default="", help="待审清单 Markdown 输出路径")
    return asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
