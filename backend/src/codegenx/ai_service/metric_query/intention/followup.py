"""B7 追问槽位继承：基线契约复用判定 + intent 槽位合并（纯函数）。

设计（《问数TODO》B7）：
  - 追问（"那华南呢""换成今年"）只携带变化槽位，未携带槽位从会话最近基线契约继承；
  - 合并后的完整 intent 重新过 QueryIntent.parse + 全门禁（继承不绕门禁）；
  - 结果操作类追问（patch 未改变任何数据槽位）直接复用基线契约执行，数字不漂移；
  - 基线不可复用（跨用户/跨会话/跨数据源/非 compiled）一律 fail-closed。

filters/dimensions/metrics 等列表槽位语义为**整体替换**（"只看华南"= filters 全量覆盖），
不做跨槽拼接；追问想保留原过滤时应显式重传。

隔离说明：本模块只依赖意图模型与错误协议，不依赖契约持久化层与编译编排；
作为 B7 接口保留，恢复追问链路时从入口接线。

当前状态：契约查询主链路**未启用**追问——模型只产出完整 intent（check_completeness
要求 metrics/fields 非空），"缺槽位即追问 patch"的判定在主链路不可达。本模块作为
B7 接口保留（merge_intent 为入口方法：输入 intent，输出合并后的 intent），恢复
追问链路时从入口接线，不经契约查询编译编排。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from codegenx.ai_service.metric_query.constants import ErrorCode, QAError
from codegenx.ai_service.metric_query.intention.intent import QueryIntent


class FollowupBaseline(Protocol):
    """基线契约的可复用判定所需字段（契约持久化载体的结构子集，意图层不依赖持久化层）。"""

    id: int
    status: str
    datasource: str
    session_id: str
    contract_json: Mapping[str, Any]


# 可继承槽位（intentType 不参与继承：追问类型由链路推断，merged 保持基线类型）
LIST_SLOTS = ("metrics", "derived", "fields", "dimensions", "filters", "order", "having")
SCALAR_SLOTS = ("limit", "compare")


@dataclass(frozen=True)
class FollowupMerge:
    """合并结果：完整 intent 载荷 + 变化槽位 + 审计说明。"""

    merged_payload: dict[str, Any]
    changed_slots: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    base_contract_id: int = 0
    # 合并后已重新过完整校验的 intent 模型：调用方直接使用，免二次 parse
    merged_model: QueryIntent | None = None

    @property
    def pure_reuse(self) -> bool:
        """结果操作类追问：patch 未改变任何数据槽位，可直接复用基线契约。"""
        return not self.changed_slots


def merge_intent(
    base_payload: Mapping[str, Any],
    patch: QueryIntent,
    *,
    base_contract_id: int = 0,
) -> FollowupMerge:
    """追问合并入口：输入基线契约 intent 载荷 + 已解析的追问 intent，输出合并后的完整 intent。

    patch 为入口已解析校验的 QueryIntent（一次解析、全链复用）；合并产物重新经
    parse 校验（unsafe 扫描 + 白名单），继承不绕过 intent 校验。

    当前契约查询主链路未启用追问（完整 intent 直进编译）；本方法作为 B7 接口保留，
    供后续恢复追问链路时从入口调用。
    """
    base = QueryIntent.parse(base_payload)

    updates: dict[str, Any] = {}
    changed: list[str] = []
    inherited: list[str] = []

    for slot in LIST_SLOTS:
        patch_value = getattr(patch, slot)
        if patch_value:
            updates[slot] = patch_value
            changed.append(slot)
        else:
            inherited.append(slot)

    if patch.limit and patch.limit > 0:
        updates["limit"] = patch.limit
        changed.append("limit")
    else:
        inherited.append("limit")

    if patch.compare:
        updates["compare"] = patch.compare
        changed.append("compare")
    else:
        inherited.append("compare")

    # time 槽位子合并：patch 只带 grain/basis（"按月看"）时叠加在基线时间上；
    # 带 preset 或 start/end（"换成今年"）时整体替换。
    if patch.time is not None:
        if patch.time.preset or patch.time.start or patch.time.end:
            updates["time"] = patch.time
            changed.append("time")
        elif base.time is not None and (patch.time.grain or patch.time.basis):
            updates["time"] = base.time.model_copy(
                update={"grain": patch.time.grain or base.time.grain, "basis": patch.time.basis or base.time.basis}
            )
            changed.append("time.grain" if patch.time.grain else "time.basis")
        elif base.time is None:
            updates["time"] = patch.time
            changed.append("time")
        else:
            inherited.append("time")
    else:
        inherited.append("time")

    merged = base.model_copy(update=updates)
    # 重新走完整校验（model_copy 不触发 validator；merged 必须整体过一遍白名单与注入扫描）
    validated = QueryIntent.parse(merged.model_dump())

    notes = [f"追问继承基线契约 #{base_contract_id}" if base_contract_id else "追问继承基线契约"]
    if changed:
        notes.append(f"覆盖槽位: {', '.join(changed)}")
    if inherited:
        notes.append(f"继承槽位: {', '.join(inherited)}")
    if not changed:
        notes.append("未改变任何槽位，可直接复用基线契约")

    return FollowupMerge(
        merged_payload=validated.model_dump(),
        changed_slots=tuple(changed),
        notes=tuple(notes),
        base_contract_id=int(base_contract_id),
        merged_model=validated,
    )


def is_partial_intent(payload: Mapping[str, Any]) -> bool:
    """B7 追问识别（纯函数）：intent 未携带 metrics 且未携带 fields 视为追问 patch。"""
    return not payload.get("metrics") and not payload.get("fields")


def check_baseline_reusable(
    row: FollowupBaseline,
    *,
    datasource: str,
    user_id: str,
    session_id: str,
) -> int:
    """基线契约可复用判定（fail-closed）：通过返回契约 id，失败抛 QAError。

    - status 必须 compiled（rejected/fallback 不可作为追问基线）；
    - 数据源一致（跨数据源继承槽位会编出错误口径）；
    - 用户一致（契约绑定编译用户，防止读到他人注入范围）；
    - 会话一致（契约 id 只应来自同一会话的工具结果，禁止跨会话引用）。

    语义/权限版本失效不在此判定——复用分支由 execute_contract 的既有失效校验兜底，
    合并分支全量重跑门禁天然使用当前版本。
    """
    contract_id = int(row.id or 0)
    if str(row.status or "") != "compiled":
        raise QAError(
            ErrorCode.E_SEMANTIC_STALE,
            f"基线契约 #{contract_id} 状态为 {row.status}，不可作为追问基线",
            hint="请用完整 intent 重新提问",
            retryable=False,
        )
    if str(row.datasource or "") != str(datasource):
        raise QAError(
            ErrorCode.E_INTENT_INCOMPLETE,
            f"基线契约 #{contract_id} 属于数据源 {row.datasource}，与当前数据源 {datasource} 不一致",
            hint="切换数据源后请用完整 intent 重新提问",
        )
    contract = row.contract_json if isinstance(row.contract_json, Mapping) else {}
    contract_user = str(contract.get("user_id") or "")
    if contract_user and contract_user != str(user_id):
        raise QAError(
            ErrorCode.E_PERMISSION_DENIED,
            f"基线契约 #{contract_id} 属于其他用户，禁止追问复用",
            retryable=False,
        )
    row_session = str(row.session_id or "")
    if row_session and session_id and row_session != str(session_id):
        raise QAError(
            ErrorCode.E_PERMISSION_DENIED,
            f"基线契约 #{contract_id} 不属于当前会话，禁止跨会话追问复用",
            hint="请用完整 intent 重新提问",
            retryable=False,
        )
    return contract_id
