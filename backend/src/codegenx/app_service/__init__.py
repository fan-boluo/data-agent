"""app_service 公共 API：仅 re-export 跨域消费的 service 用例。

跨域（gateway / ai_service / resource_service）只依赖本模块导出的函数，
不直接 import 本域子包的 repository / model / 私有 DTO。
"""

from codegenx.app_service.access import (
    get_access_role,
    require_manager,
    require_participant,
    require_participant_by_id,
)
from codegenx.app_service.dataset.service import (
    allowed_schemas,
    list_allowed_datasets,
    require_dataset,
    resolve_allowed_schemas,
)

__all__ = [
    "allowed_schemas",
    "get_access_role",
    "list_allowed_datasets",
    "require_dataset",
    "require_manager",
    "require_participant",
    "require_participant_by_id",
    "resolve_allowed_schemas",
]
