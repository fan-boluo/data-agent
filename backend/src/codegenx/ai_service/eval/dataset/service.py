"""题集 + 版本业务服务（用例、业务校验、VO 组装）。"""

from __future__ import annotations

from codegenx.ai_service.eval.dataset import repository as dataset_repo
from codegenx.ai_service.eval.dataset.constants import VERSION_DIFF_FIELDS
from codegenx.ai_service.eval.dataset.request import (
    DatasetUpsertRequest,
    VersionPublishRequest,
)
from codegenx.ai_service.eval.dataset.vo import (
    DatasetResponse,
    DatasetVersionResponse,
    VersionDiffResponse,
    VersionDiffSummary,
)
from db.postgres.tables import telemetry as m
from shared.exceptions.error_code import ErrorCode
from shared.exceptions.throw_utils import ThrowUtils

# ============================================================= 公共 API（跨子包调用）


async def require_dataset(dataset_id: int) -> DatasetResponse:
    """按 id 取题集，不存在抛 NOT_FOUND（供 case / run 复用）。"""
    row = await dataset_repo.get_dataset(dataset_id)
    if row is None:
        ThrowUtils.throw(ErrorCode.NOT_FOUND_ERROR, "题集不存在")
    return DatasetResponse.model_validate(row)


async def get_dataset_ref(
    dataset_id: int | None,
    dataset_name: str | None,
) -> DatasetResponse:
    """按 id 或 name 取题集（run 创建用），不存在抛 NOT_FOUND。"""
    row = await dataset_repo.get_dataset(dataset_id, dataset_name)
    if row is None:
        ThrowUtils.throw(ErrorCode.NOT_FOUND_ERROR, "题集不存在")
    return DatasetResponse.model_validate(row)


async def require_version(version_id: int) -> DatasetVersionResponse:
    """按 id 取版本，不存在抛 NOT_FOUND。"""
    row = await dataset_repo.get_version(version_id)
    if row is None:
        ThrowUtils.throw(ErrorCode.NOT_FOUND_ERROR, "版本不存在")
    return DatasetVersionResponse.model_validate(row)


async def list_version_cases(version_id: int, limit: int = 0) -> list[m.EvalCaseVersion]:
    """版本快照题目（run 消费口径），供 runner 重放评分。"""
    return await dataset_repo.list_version_cases(version_id, limit)


# ============================================================= 题集管理


async def list_datasets() -> list[DatasetResponse]:
    """题集列表 + 题数统计（一次分组查询按 dataset_id 合并）。"""
    counts = {dataset_id: (total, verified) for dataset_id, total, verified in await dataset_repo.list_case_counts()}
    out: list[DatasetResponse] = []
    for dataset in await dataset_repo.list_datasets():
        item = DatasetResponse.model_validate(dataset)
        item.case_total, item.case_verified = counts.get(dataset.id, (0, 0))
        out.append(item)
    return out


async def create_dataset(payload: DatasetUpsertRequest) -> DatasetResponse:
    row = await dataset_repo.create_dataset(payload.name.strip(), payload.description.strip())
    if row is None:
        ThrowUtils.throw(ErrorCode.PARAMS_ERROR, "题集名称已存在")
    return DatasetResponse.model_validate(row)


async def update_dataset(dataset_id: int, payload: DatasetUpsertRequest) -> DatasetResponse:
    if await dataset_repo.dataset_name_taken(payload.name.strip(), exclude_id=dataset_id):
        ThrowUtils.throw(ErrorCode.PARAMS_ERROR, "题集名称已存在")
    row = await dataset_repo.update_dataset(dataset_id, payload.name.strip(), payload.description.strip())
    if row is None:
        ThrowUtils.throw(ErrorCode.NOT_FOUND_ERROR, "题集不存在")
    return DatasetResponse.model_validate(row)


async def delete_dataset(dataset_id: int) -> None:
    await require_dataset(dataset_id)
    if await dataset_repo.has_run_reference(dataset_id):
        ThrowUtils.throw(ErrorCode.PARAMS_ERROR, "题集存在关联评测运行，禁止删除")
    await dataset_repo.delete_dataset(dataset_id)


# ============================================================= 题集版本


async def publish_version(dataset_id: int, payload: VersionPublishRequest) -> DatasetVersionResponse:
    """发布版本：行级快照当前全部题目，历史 run 绑定后不受题集修订影响。"""
    await require_dataset(dataset_id)
    row = await dataset_repo.publish_version(dataset_id, payload.remark.strip(), payload.source.strip() or "manual")
    if row is None:
        ThrowUtils.throw(ErrorCode.PARAMS_ERROR, "题集暂无题目，无法发布版本")
    return DatasetVersionResponse.model_validate(row)


async def list_versions(dataset_id: int) -> list[DatasetVersionResponse]:
    await require_dataset(dataset_id)
    return [DatasetVersionResponse.model_validate(r) for r in await dataset_repo.list_versions(dataset_id)]


async def get_version(version_id: int) -> DatasetVersionResponse:
    return await require_version(version_id)


async def diff_version(version_id: int, against_id: int | None) -> VersionDiffResponse:
    """版本 diff：against_id 缺省与"当前草稿"题集比较（发布前自检）。"""
    base = await require_version(version_id)
    if against_id:
        target = await require_version(against_id)
        if target.dataset_id != base.dataset_id:
            ThrowUtils.throw(ErrorCode.PARAMS_ERROR, "版本不属于同一题集")
        target_cases = _case_map(await dataset_repo.version_case_rows(against_id))
        target_meta: dict = target.model_dump()
    else:
        target_meta = {"draft": True, "dataset_id": base.dataset_id}
        target_cases = _case_map(await dataset_repo.draft_case_rows(base.dataset_id))
    base_cases = _case_map(await dataset_repo.version_case_rows(version_id))

    added = [
        {"caseCode": k, "question": v.question, "status": v.status}
        for k, v in target_cases.items()
        if k not in base_cases
    ]
    removed = [
        {"caseCode": k, "question": v.question, "status": v.status}
        for k, v in base_cases.items()
        if k not in target_cases
    ]
    changed = []
    for key, new in target_cases.items():
        old = base_cases.get(key)
        if old is None:
            continue
        fields = {
            f: {"base": getattr(old, f), "target": getattr(new, f)}
            for f in VERSION_DIFF_FIELDS
            if getattr(old, f) != getattr(new, f)
        }
        if fields:
            changed.append({"caseCode": key, "question": new.question, "fields": fields})
    return VersionDiffResponse(
        base=base.model_dump(),
        target=target_meta,
        added=added,
        removed=removed,
        changed=changed,
        summary=VersionDiffSummary(
            added=len(added),
            removed=len(removed),
            changed=len(changed),
            unchanged=len(set(base_cases) & set(target_cases)) - len(changed),
        ),
    )


def _case_map(
    rows: list[m.EvalCase] | list[m.EvalCaseVersion],
) -> dict[str, m.EvalCase | m.EvalCaseVersion]:
    """diff 对齐键：case_code 优先，空则用原题 id（题集内 case_code 唯一）。"""
    return {(r.case_code or f"#{getattr(r, 'case_id', r.id)}"): r for r in rows}
