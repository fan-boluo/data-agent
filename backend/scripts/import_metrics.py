"""按指标卡 JSON 批量导入 semantic.meta_metric。

默认读取 init/car_biz/metrics.json（数据集自带的指标定义），可用 --file 覆盖。

用法（在 backend 目录执行）：
  # 先校验，不写库
  .venv/Scripts/python.exe scripts/import_metrics.py --datasource business --dry-run

  # 正式导入（默认把状态强制为 draft，审核仍由管理端完成）
  .venv/Scripts/python.exe scripts/import_metrics.py --datasource business

  # 离线结构校验（不连库，跳过重名/字段存在性检查）
  .venv/Scripts/python.exe scripts/import_metrics.py --offline --dry-run

校验项：必填与文件内重名、expression/formula 二选一、aggregator/formula.op
封闭集合、expression.field 必须是已登记列、默认时间字段与维度白名单提示、
examples 至少 3 条。写入统一走 metric_service，重名判重由 service + DB 唯一键兜底。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sqlalchemy import select

from codegenx.ai_service.semantic.metrics import metric_service
from db.postgres.orm_session import session_scope
from db.postgres.tables import semantic as m

DEFAULT_TEMPLATE = Path(__file__).resolve().parents[2] / "init" / "car_biz" / "metrics.json"

_AGGREGATORS = {"SUM", "COUNT", "COUNT_DISTINCT", "AVG", "MAX", "MIN"}
_FORMULA_OPS = {"ADD", "SUBTRACT", "MULTIPLY", "DIVIDE"}
_STATUSES = {"draft", "verified", "deprecated"}
_SOURCE_TYPES = {"t1", "realtime"}

_ALLOWED_FIELDS = (
    "name",
    "biz_name",
    "schema_name",
    "table_name",
    "grain",
    "expression",
    "formula",
    "synonyms",
    "definition",
    "default_filters",
    "default_time_field",
    "dimensions",
    "family_id",
    "discriminator",
    "confusable_with",
    "examples",
    "source_type",
    "is_additive",
    "unit",
    "output_format",
    "effective_from",
    "owner",
)


@dataclass
class Catalog:
    """库内现状：数据源名 → id、指标名、(schema, table, column) → 表状态。"""

    datasource_ids: dict[str, int] = field(default_factory=dict)
    metric_names: set[str] = field(default_factory=set)
    column_status: dict[tuple[str, str, str], str] = field(default_factory=dict)


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def error(self, name: str, message: str) -> None:
        self.errors.append(f"[错误] {name}: {message}")

    def warn(self, name: str, message: str) -> None:
        self.warnings.append(f"[提醒] {name}: {message}")


async def _load_catalog() -> Catalog:
    catalog = Catalog()
    async with session_scope() as db:
        for row in (await db.execute(select(m.MetaDatasource.id, m.MetaDatasource.name))).all():
            catalog.datasource_ids[row.name] = int(row.id)
        catalog.metric_names = set((await db.scalars(select(m.MetaMetric.name))).all())
        rows = (
            await db.execute(
                select(m.MetaSchema.name, m.MetaTable.name, m.MetaColumn.name, m.MetaTable.status)
                .join(m.MetaTable, m.MetaTable.schema_id == m.MetaSchema.id)
                .join(m.MetaColumn, m.MetaColumn.table_id == m.MetaTable.id)
            )
        ).all()
        for schema_name, table_name, column_name, table_status in rows:
            catalog.column_status[(schema_name, table_name, column_name)] = table_status
    return catalog


def _parse_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _resolve_datasource(item: dict[str, Any], datasource: str | None, catalog: Catalog, name: str, report: Report) -> int | None:
    if datasource:
        ds_id = catalog.datasource_ids.get(datasource)
        if ds_id is None:
            report.error(name, f"数据源「{datasource}」未登记，可选: {sorted(catalog.datasource_ids)}")
            return None
        return ds_id
    raw = item.get("datasource_id")
    if not isinstance(raw, int) or raw <= 0:
        report.error(name, "未传 --datasource 时，模板必须提供正整数 datasource_id")
        return None
    return raw


def _validate(
    item: dict[str, Any],
    catalog: Catalog,
    *,
    datasource: str,
    offline: bool,
    keep_status: bool,
    name: str,
    report: Report,
) -> dict[str, Any] | None:
    """返回可直接交给 metric_service.create_metric 的 kwargs；有问题返回 None。"""
    metric_name = str(item.get("name") or "").strip()
    if not metric_name:
        report.error(name, "name 不能为空")
        return None
    ds_id = None if offline else _resolve_datasource(item, datasource or None, catalog, metric_name, report)
    if not offline and ds_id is None:
        return None

    expression = item.get("expression")
    formula = item.get("formula")
    if (expression is None) == (formula is None):
        report.error(metric_name, "expression 与 formula 必须且只能填一个")
        return None
    if expression is not None:
        if not isinstance(expression, dict):
            report.error(metric_name, "expression 必须是对象")
            return None
        field_name = str(expression.get("field") or "").strip()
        aggregator = str(expression.get("aggregator") or "").strip().upper()
        if not field_name:
            report.error(metric_name, "expression.field 不能为空")
            return None
        if aggregator not in _AGGREGATORS:
            report.error(metric_name, f"非法 aggregator: {aggregator}")
            return None
        expression = {**expression, "field": field_name, "aggregator": aggregator}
        if not offline:
            schema_name = str(item.get("schema_name") or "").strip()
            table_name = str(item.get("table_name") or "").strip()
            key = (schema_name, table_name, field_name)
            status = catalog.column_status.get(key)
            if status is None:
                report.error(metric_name, f"度量列未登记: {schema_name}.{table_name}.{field_name}")
                return None
            if status != "verified":
                report.warn(metric_name, f"来源表 {schema_name}.{table_name} 状态为 {status}，编译前需核验")
            for logical in (str(item.get("default_time_field") or ""), *(item.get("dimensions") or [])):
                if not logical:
                    continue
                if (schema_name, table_name, str(logical)) not in catalog.column_status:
                    report.warn(metric_name, f"列未登记: {schema_name}.{table_name}.{logical}")
    else:
        if not isinstance(formula, dict) or str(formula.get("op") or "").strip().upper() not in _FORMULA_OPS:
            report.error(metric_name, f"formula.op 必须是 {sorted(_FORMULA_OPS)} 之一")
            return None
        formula = {**formula, "op": str(formula["op"]).strip().upper()}

    if len(item.get("examples") or []) < 3:
        report.warn(metric_name, "examples 少于 3 条，影响召回与 few-shot")
    source_type = str(item.get("source_type") or "t1")
    if source_type not in _SOURCE_TYPES:
        report.error(metric_name, f"非法 source_type: {source_type}")
        return None
    status = str(item.get("status") or "draft")
    if keep_status and status not in _STATUSES:
        report.error(metric_name, f"非法 status: {status}")
        return None

    try:
        effective_from = _parse_date(item.get("effective_from"))
    except ValueError:
        report.error(metric_name, "effective_from 必须是 YYYY-MM-DD")
        return None

    if not offline and metric_name in catalog.metric_names:
        report.error(metric_name, "库中已存在同名指标")
        return None

    kwargs: dict[str, Any] = {key: item[key] for key in _ALLOWED_FIELDS if key in item}
    if offline:
        raw_id = item.get("datasource_id")
        kwargs["datasource_id"] = raw_id if isinstance(raw_id, int) and raw_id > 0 else 0
    else:
        kwargs["datasource_id"] = ds_id
    kwargs["name"] = metric_name
    kwargs["expression"] = expression
    kwargs["formula"] = formula
    kwargs["effective_from"] = effective_from
    kwargs["status"] = status if keep_status else "draft"
    return kwargs


async def _run(args: argparse.Namespace) -> int:
    path = Path(args.file).expanduser()
    payload = json.loads(path.read_text(encoding="utf-8"))
    items = payload.get("metrics") if isinstance(payload, dict) else payload
    if not isinstance(items, list) or not items:
        print(f"模板中没有 metrics 数组或数组为空: {path}")
        return 2

    catalog = Catalog() if args.offline else await _load_catalog()
    if args.datasource and not args.offline and args.datasource not in catalog.datasource_ids:
        print(f"数据源「{args.datasource}」未登记，可选: {sorted(catalog.datasource_ids)}")
        return 2

    report = Report()
    seen: set[str] = set()
    prepared: list[dict[str, Any]] = []
    for index, item in enumerate(items, start=1):
        label = f"#{index}"
        if not isinstance(item, dict):
            report.error(label, "指标条目必须是对象")
            continue
        validated = _validate(
            item,
            catalog,
            datasource=args.datasource,
            offline=args.offline,
            keep_status=args.keep_status,
            name=label,
            report=report,
        )
        if validated is None:
            continue
        metric_name = validated["name"]
        if metric_name in seen:
            report.error(metric_name, "文件内重名")
            continue
        seen.add(metric_name)  # 同批次重名判重
        prepared.append(validated)

    for line in report.warnings:
        print(line)
    for line in report.errors:
        print(line)
    print(f"校验结果: {len(prepared)} 条可导入，{len(report.errors)} 错误，{len(report.warnings)} 提醒")
    if args.dry_run:
        print("dry-run：未写库")
        return 0 if not report.errors else 1

    created = 0
    failed = 0
    for kwargs in prepared:
        try:
            metric_id = await metric_service.create_metric(**kwargs)
            created += 1
            print(f"[已导入] {kwargs['name']} (id={metric_id}, status={kwargs['status']})")
        except Exception as exc:  # 单条失败不影响后续指标
            failed += 1
            print(f"[失败] {kwargs['name']}: {exc}")
    print(f"导入完成: 成功 {created}，失败 {failed}，校验未通过 {len(report.errors)}")
    return 0 if failed == 0 and not report.errors else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="按指标卡录入模板批量导入 semantic.meta_metric")
    parser.add_argument("--file", default=str(DEFAULT_TEMPLATE), help="指标 JSON 路径，默认 init/car_biz/metrics.json")
    parser.add_argument("--datasource", default="", help="数据源名（如 business），覆盖模板中的 datasource_id")
    parser.add_argument("--dry-run", action="store_true", help="只校验不写库")
    parser.add_argument("--offline", action="store_true", help="不连库，只做结构校验")
    parser.add_argument("--keep-status", action="store_true", help="保留模板 status；默认强制写 draft")
    return asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
