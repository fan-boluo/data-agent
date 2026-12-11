"""列角色离线草拟：为 role=unknown 的列规则推断 role/default_agg，输出待审清单。

用法（在 backend 目录执行）：
  # 先预览，不写库
  .venv/Scripts/python.exe scripts/draft_column_roles.py --datasource business --schema car_biz --dry-run

  # 正式写入草拟（只填 role=unknown 的列；default_agg 仅在为空时填），并导出待审清单
  .venv/Scripts/python.exe scripts/draft_column_roles.py --datasource business --schema car_biz --out role_draft.md

  # 修正旧规则误判：把审计字段（update_time 等）退回 unknown，再重新草拟
  .venv/Scripts/python.exe scripts/draft_column_roles.py --reset-audit --out role_draft.md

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

from codegenx.ai_service.semantic.collection.role_draft import Draft, draft_column_role, is_audit_column
from db.postgres.orm_session import session_scope
from db.postgres.tables import semantic as m


async def _collect(
    datasource: str, schema: str
) -> list[tuple[int, str, str, str, str, str, str, str]]:
    """返回全部列 (id, schema, table, column, data_type, comment, current_role, default_agg)。

    清单展示全量列并标注库内现有角色；写库仍只处理 role=unknown 的列。
    """
    async with session_scope() as db:
        stmt = (
            select(
                m.MetaColumn.id,
                m.MetaSchema.name.label("schema_name"),
                m.MetaTable.name.label("table_name"),
                m.MetaColumn.name.label("column_name"),
                m.MetaColumn.data_type,
                m.MetaColumn.comment,
                m.MetaColumn.role,
                m.MetaColumn.default_agg,
            )
            .join(m.MetaTable, m.MetaTable.id == m.MetaColumn.table_id)
            .join(m.MetaSchema, m.MetaSchema.id == m.MetaTable.schema_id)
            .join(m.MetaDatasource, m.MetaDatasource.id == m.MetaSchema.datasource_id)
            .where(m.MetaDatasource.name == datasource, m.MetaTable.status != "deprecated")
            .order_by(m.MetaSchema.name, m.MetaTable.name, m.MetaColumn.ordinal)
        )
        if schema:
            stmt = stmt.where(m.MetaSchema.name == schema)
        return [
            (
                int(r.id),
                r.schema_name,
                r.table_name,
                r.column_name,
                r.data_type,
                r.comment,
                r.role,
                r.default_agg or "",
            )
            for r in await db.execute(stmt)
        ]


async def _audit_reset_candidates(
    datasource: str, schema: str
) -> list[tuple[int, str]]:
    """找出已被草拟成业务角色的审计字段（id, schema.table.column）。"""
    async with session_scope() as db:
        stmt = (
            select(
                m.MetaColumn.id,
                m.MetaSchema.name.label("schema_name"),
                m.MetaTable.name.label("table_name"),
                m.MetaColumn.name.label("column_name"),
            )
            .join(m.MetaTable, m.MetaTable.id == m.MetaColumn.table_id)
            .join(m.MetaSchema, m.MetaSchema.id == m.MetaTable.schema_id)
            .join(m.MetaDatasource, m.MetaDatasource.id == m.MetaSchema.datasource_id)
            .where(m.MetaDatasource.name == datasource, m.MetaColumn.role != "unknown")
            .order_by(m.MetaSchema.name, m.MetaTable.name, m.MetaColumn.ordinal)
        )
        if schema:
            stmt = stmt.where(m.MetaSchema.name == schema)
        return [
            (int(r.id), f"{r.schema_name}.{r.table_name}.{r.column_name}")
            for r in await db.execute(stmt)
            if is_audit_column(r.column_name)
        ]


async def _reset_audit_roles(ids: list[int]) -> None:
    """把误草拟的审计字段退回 unknown，避免参与业务时间/维度检索。"""
    if not ids:
        return
    async with session_scope() as db:
        await db.execute(
            sa.update(m.MetaColumn)
            .where(m.MetaColumn.id.in_(ids))
            .values(role="unknown", default_agg=None, updated_at=sa.func.now())
        )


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
    datasource: str,
    schema: str,
    drafts: list[tuple[str, str, str, str, Draft, str, str]],
    written: bool,
) -> str:
    """清单展示全量列：库内已有角色优先展示，其余列显示新规则草拟结果。"""
    resolved = []
    for tbl, col, dtype, comment, draft, current_role, current_agg in drafts:
        role = current_role if current_role != "unknown" else draft.role
        agg = current_agg if current_role != "unknown" else draft.default_agg
        resolved.append((tbl, col, dtype, comment, draft, role, agg))
    hit = [r for r in resolved if r[5] != "unknown"]
    lines = [
        "# 列角色草拟清单（待审核）",
        "",
        f"> 数据源 {datasource} · schema {schema or '全部'} · 命中 {len(hit)}/{len(resolved)} 列 · "
        f"{'已写入草拟' if written else 'DRY-RUN 未写库'}",
        "",
        "规则草拟，**须管理员在 admin 页复核**；清单展示全量列，库内已有标注优先展示；"
        "写库只填 role=unknown 的列，人工标注不受影响。",
        "",
        "| 表.列 | 类型 | 草拟 role | default_agg | 依据 |",
        "|---|---|---|---|---|",
    ]
    for tbl, col, dtype, _comment, draft, role, agg in resolved:
        shown_role = role if role != "unknown" else "—（跳过）"
        reason = draft.reason
        lines.append(f"| {tbl}.{col} | {dtype} | {shown_role} | {agg or '—'} | {reason} |")
    lines.append("")
    return "\n".join(lines)


async def _run(args: argparse.Namespace) -> int:
    audit_rows = await _audit_reset_candidates(args.datasource, args.schema)
    if audit_rows:
        print(f"发现 {len(audit_rows)} 个审计字段被误草拟：")
        for _, label in audit_rows:
            print(f"  - {label}")
        if args.reset_audit and not args.dry_run:
            await _reset_audit_roles([col_id for col_id, _ in audit_rows])
            print("已将上述审计字段退回 role=unknown")
        else:
            print("未回退；如需清掉库内错误草拟，请加 --reset-audit（且不能是 --dry-run）")

    rows = await _collect(args.datasource, args.schema)
    if not rows:
        print("无列数据（或数据源/schema 不存在）")
        return 0

    drafts: list[tuple[str, str, str, str, Draft, str, str]] = []
    updates: list[tuple[int, Draft]] = []
    for col_id, schema_name, table_name, col_name, dtype, comment, current_role, current_agg in rows:
        draft = draft_column_role(col_name, comment, dtype)
        drafts.append(
            (f"{schema_name}.{table_name}", col_name, dtype, comment, draft, current_role, current_agg)
        )
        if current_role == "unknown" and draft.role != "unknown":
            updates.append((col_id, draft))

    written = False
    if not args.dry_run:
        count = await _write_updates(updates)
        print(f"已写入草拟 {count} 列（仅 role=unknown 的行）")
        written = True
    else:
        print(f"DRY-RUN：将写入草拟 {len(updates)} 列，清单共 {len(rows)} 列，未写库")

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
    parser.add_argument(
        "--reset-audit",
        action="store_true",
        help="把已误草拟为业务角色的审计字段（update_time 等）退回 unknown",
    )
    parser.add_argument("--out", default="", help="待审清单 Markdown 输出路径")
    return asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
