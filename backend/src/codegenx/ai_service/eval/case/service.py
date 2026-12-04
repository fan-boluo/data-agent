"""题目业务服务：管理端 CRUD + 入库/校验编排。

分层：constants.py 结构校验 Schema、request.py/vo.py 入参出参、
ingest_check.py 纯函数语义校验、repository.py 数据访问、score service 业务库取数。
"""

from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import jsonschema

from codegenx.ai_service.eval.case import ingest_check
from codegenx.ai_service.eval.case import repository as case_repo
from codegenx.ai_service.eval.case.constants import CASE_SCHEMA
from codegenx.ai_service.eval.case.request import CaseListRequest, CaseUpdateRequest
from codegenx.ai_service.eval.case.vo import (
    CaseDetail,
    CaseListItem,
    CasePageResponse,
    ImportResultResponse,
    VerifyResultResponse,
)
from codegenx.ai_service.eval.dataset import service as dataset_service
from codegenx.ai_service.eval.score import service as score_service
from codegenx.ai_service.utils.config import config
from db.postgres.tables import telemetry as m
from shared.exceptions.error_code import ErrorCode
from shared.exceptions.throw_utils import ThrowUtils

# ============================================================= 公共 API（跨子包调用）


async def require_case(case_id: int) -> CaseDetail:
    """取题目全量，不存在抛 NOT_FOUND（供 review / run 复用）。"""
    row = await case_repo.get_case(case_id)
    if row is None:
        ThrowUtils.throw(ErrorCode.NOT_FOUND_ERROR, "题目不存在")
    return CaseDetail.model_validate(row)


async def list_verified_cases(dataset_id: int, limit: int = 0) -> list[m.EvalCase]:
    """run 消费口径的题目（verified 且判定配置齐备），供 runner 重放评分。"""
    return await case_repo.list_cases(dataset_id, limit)


# ============================================================= 题集 JSON 校验


def validate_cases(cases: list[dict[str, Any]]) -> list[str]:
    """校验题集 JSON 数组，返回错误信息列表（空列表=通过）。"""
    errors: list[str] = []
    validator = jsonschema.Draft7Validator(CASE_SCHEMA)
    for idx, case in enumerate(cases):
        case_id = case.get("id") or f"#{idx}"
        # 包成单元素数组走顶层 array schema，absolute_path 的整数索引 0 是外层数组下标，过滤掉
        for err in sorted(validator.iter_errors([case]), key=lambda e: e.path):
            path = [p for p in err.absolute_path if not isinstance(p, int)]
            loc = ".".join(str(p) for p in path) or "<root>"
            errors.append(f"题 {case_id} [{loc}]: {err.message}")
    return errors


def load_cases_file(path: str | Path) -> tuple[list[dict[str, Any]], list[str]]:
    """读题集文件（顶层 JSON 数组），返回 (cases, 解析错误)。"""
    raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))  # 容忍 BOM
    if not isinstance(raw, list):
        return [], ["题集文件顶层必须是 JSON 数组"]
    return raw, []


# ============================================================= 题目管理


async def list_dataset_cases(dataset_id: int, query: CaseListRequest) -> CasePageResponse:
    await dataset_service.require_dataset(dataset_id)
    rows, total = await case_repo.list_cases_admin(
        dataset_id,
        status=query.status,
        answer_type=query.answer_type,
        difficulty=query.difficulty,
        keyword=query.keyword,
        page=query.page,
        size=query.page_size,
    )
    return CasePageResponse(total=total, items=[CaseListItem.model_validate(r) for r in rows])


async def get_case(case_id: int) -> CaseDetail:
    return await require_case(case_id)


async def update_case(case_id: int, payload: CaseUpdateRequest) -> CaseDetail:
    """编辑题目：任何修改置回 draft；sqlQuery 变更时参考结果失效清空。"""
    if all(
        value is None
        for value in (
            payload.question,
            payload.difficulty,
            payload.tables_used,
            payload.sql_query,
            payload.text_config,
        )
    ):
        ThrowUtils.throw(ErrorCode.PARAMS_ERROR, "无可编辑字段")
    row = await case_repo.update_case(
        case_id,
        question=payload.question,
        difficulty=payload.difficulty,
        tables_used=payload.tables_used,
        sql_query=payload.sql_query,
        text_config=payload.text_config,
    )
    if row is None:
        ThrowUtils.throw(ErrorCode.NOT_FOUND_ERROR, "题目不存在")
    return CaseDetail.model_validate(row)


async def delete_case(case_id: int) -> None:
    await require_case(case_id)
    if await case_repo.has_run_item_reference(case_id):
        ThrowUtils.throw(ErrorCode.PARAMS_ERROR, "题目已被评测运行引用，禁止删除")
    await case_repo.delete_case(case_id)


# ============================================================= 入库编排（API 与 CLI 共用）


async def import_cases_json(
    cases: list[dict[str, Any]],
    dataset_id: int | None = None,
    name: str = "",
    status: str | None = None,
    description: str = "",
    default_db: str = "",
) -> ImportResultResponse:
    """题集 JSON 导入主流程（API 上传与 CLI import-cases 共用）。

    流程：Schema 校验 → 参考 SQL 回填 expected_result → 语义校验 → 落库。
    任一题出现 error 级问题则整体不入库；warning 仅随结果返回。
    """
    schema_errors = validate_cases(cases)
    if schema_errors:
        return ImportResultResponse(ok=False, errors=schema_errors[:50])

    default_window = int(config.eval_config.default_window)
    prepared: list[dict[str, Any]] = []
    warnings: list[str] = []
    errors: list[str] = []
    for case in cases:
        case_id = str(case.get("id") or "")
        answer_type = case["answer_type"]
        db_name = str(default_db or case.get("db") or "")
        expected = None
        if answer_type == "sql":
            if not db_name:
                warnings.append(f"题 {case_id}: sql 题缺 db（取空）")
            expected, err = await backfill_expected_result(db_name, case["sql"]["query"])
            if err:
                errors.append(f"题 {case_id}: {err}")
                continue
        issues = ingest_check.runtime_checks(case, expected, default_window)
        errs = [i["msg"] for i in issues if i["level"] == "error"]
        if errs:
            errors.extend(f"题 {case_id}: {m}" for m in errs)
            continue
        warnings.extend(f"题 {case_id}: {i['msg']}" for i in issues if i["level"] == "warning")
        sql = case.get("sql") or {}
        prepared.append(
            {
                "case_code": case_id,
                "question": case["question"],
                "answer_type": answer_type,
                "db_name": db_name,
                "difficulty": case["difficulty"],
                "domain": case["domain"],
                "biz_intention": case["biz_intention"],
                "category": case.get("category") or [],
                "knowledge_id": case.get("knowledge_id") or [],
                "business_tags": case.get("business_tags") or [],
                "tables_used": case.get("tables_used") or [],
                "split": str(case.get("split") or "eval"),
                # 判定字段在此归一，题面字段直接透传
                "sql_query": sql.get("query", "") if answer_type == "sql" else "",
                "sql_compare": sql.get("compare") if answer_type == "sql" else None,
                "efficiency": bool(sql.get("efficiency", False)) if answer_type == "sql" else False,
                "expected_result": expected,
                "text_config": case.get("text") if answer_type == "text" else None,
                "status": "verified" if (status or "").lower() == "verified" else "draft",
            }
        )

    if errors:
        return ImportResultResponse(ok=False, warnings=warnings, errors=errors[:50])

    ds_id = dataset_id or await case_repo.upsert_dataset(name, description)
    n_new = n_upd = 0
    for item in prepared:
        _, inserted = await case_repo.upsert_case(ds_id, **item)
        if inserted:
            n_new += 1
        else:
            n_upd += 1
    total = await case_repo.count_dataset_cases(ds_id)
    return ImportResultResponse(
        ok=True, dataset_id=int(ds_id), inserted=n_new, updated=n_upd, total=total, warnings=warnings[:50]
    )


async def reverify_case(case_id: int) -> VerifyResultResponse:
    """单题校验（draft → verified）：重跑参考 SQL 回填 expected_result + 语义校验。"""
    row = await case_repo.get_case(case_id)
    if row is None:
        return VerifyResultResponse(ok=False, errors=["题目不存在"])
    case = _case_to_json(row)
    expected = None
    err: str | None = None
    if case["answer_type"] == "sql":
        if not case.get("db"):
            return VerifyResultResponse(ok=False, errors=["sql 题缺 db_name，无法执行参考 SQL"])
        expected, err = await backfill_expected_result(str(case["db"]), case["sql"]["query"])
        if err:
            return VerifyResultResponse(ok=False, errors=[f"题 {case['id']}: {err}"])
    issues = ingest_check.runtime_checks(case, expected, int(config.eval_config.default_window))
    errors = [i["msg"] for i in issues if i["level"] == "error"]
    warnings = [i["msg"] for i in issues if i["level"] == "warning"]
    if errors:
        return VerifyResultResponse(ok=False, warnings=warnings, errors=errors)
    await case_repo.mark_case_verified(case_id, expected)
    return VerifyResultResponse(ok=True, status="verified", warnings=warnings)


def _case_to_json(case: m.EvalCase) -> dict[str, Any]:
    """eval_cases 实体 → 标准题集 JSON（校验/回填复用同一形状）。"""
    out: dict[str, Any] = {
        "id": case.case_code,
        "answer_type": case.answer_type,
        "db": case.db_name,
        "question": case.question,
        "difficulty": case.difficulty,
        "category": case.category or [],
        "knowledge_id": case.knowledge_id or [],
        "business_tags": case.business_tags or [],
        "biz_intention": case.biz_intention or "",
        "domain": case.domain or "",
        "tables_used": case.tables_used or [],
    }
    if case.answer_type == "sql":
        out["sql"] = {
            "query": case.sql_query or "",
            "compare": case.sql_compare,
            "efficiency": bool(case.efficiency),
            "expected_result": case.expected_result,
        }
    else:
        out["text"] = case.text_config
    return out


# ============================================================= API 入口


async def import_cases(
    dataset_id: int,
    cases_json: str,
    status: str = "",
) -> ImportResultResponse:
    """上传题集 JSON 导入：顶层数组，schema 校验 → 回填 → 落库。"""
    await dataset_service.require_dataset(dataset_id)
    try:
        cases = json.loads(cases_json)
    except (UnicodeDecodeError, ValueError) as exc:
        ThrowUtils.throw(ErrorCode.PARAMS_ERROR, f"题集文件解析失败：{str(exc)[:200]}")
    if not isinstance(cases, list):
        ThrowUtils.throw(ErrorCode.PARAMS_ERROR, "题集文件顶层必须是 JSON 数组")
    result = await import_cases_json(cases, dataset_id=dataset_id, status=status or None)
    if not result.ok:
        ThrowUtils.throw(ErrorCode.PARAMS_ERROR, "；".join(result.errors[:10])[:1000])
    return result


async def verify_case(case_id: int) -> VerifyResultResponse:
    """单题校验（draft → verified）：重跑参考 SQL 回填 + 语义校验。"""
    result = await reverify_case(case_id)
    if not result.ok:
        ThrowUtils.throw(ErrorCode.PARAMS_ERROR, "；".join(result.errors)[:1000])
    return result


# ============================================================= 参考结果回填


async def backfill_expected_result(
    db_name: str,
    sql: str,
) -> tuple[dict[str, Any] | None, str | None]:
    """执行参考 SQL 回填 expected_result（列名 + 值类型 + 行集）；返回 (结果, 错误)。"""
    max_rows = int(config.eval_config.max_result_rows)
    sql = sql.strip().rstrip(";")
    if not sql:
        return None, "参考 SQL 为空"
    count, err = await score_service.read_scalar(db_name, f"SELECT count(*) FROM ({sql}) AS t")
    if err:
        return None, f"参考 SQL 执行失败：{err}"
    if int(count or 0) > max_rows:
        return None, f"参考结果 {count} 行超过上限 {max_rows}，请补充过滤条件"
    rows, err = await score_service.read_rows(db_name, f"SELECT * FROM ({sql}) AS t LIMIT {max_rows}")
    if err:
        return None, f"参考 SQL 执行失败：{err}"
    if not rows:
        return {"columns": [], "rows": [], "row_count": 0}, None
    keys = list(rows[0].keys())
    columns = [{"name": k, "type": _infer_type(rows[0][k])} for k in keys]
    return {
        "columns": columns,
        "rows": [[_cell_to_json(r[k]) for k in keys] for r in rows],
        "row_count": len(rows),
    }, None


def _infer_type(value: Any) -> str:
    """参考结果列类型推断（与 docs/标准题集设计.md §2.8 的 type 枚举一致）。"""
    if value is None:
        return "string"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, (float, Decimal)):
        return "number"
    if isinstance(value, datetime):
        return "timestamptz" if value.tzinfo else "timestamp"
    if isinstance(value, date):
        return "date"
    if isinstance(value, time):
        return "time"
    if isinstance(value, timedelta):
        return "interval"
    if isinstance(value, dict):
        return "json"
    if isinstance(value, (list, tuple)):
        return "array"
    return "string"


def _cell_to_json(value: Any) -> Any:
    """单元格值转 JSON 可序列化（时间/Decimal/bytes 统一为字符串/数字）。"""
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, bytes):
        return value.hex()
    return value
