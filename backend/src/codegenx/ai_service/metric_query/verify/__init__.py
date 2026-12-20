"""校验子包公共 API：G12 数值合理性 / C1 平台复算 / 契约失效判定 / 结果评估用例。"""

from codegenx.ai_service.metric_query.verify.claims import (
    CLAIM_TYPES,
    ClaimResult,
    build_column_aliases,
    check_derived_rows,
    verify_claims,
)
from codegenx.ai_service.metric_query.verify.sanity import (
    ABS_TOLERANCE,
    COUNT_AGGREGATORS,
    RATIO_OUTPUT_FORMATS,
    REL_TOLERANCE,
    SanityReport,
    TruncationReport,
    build_card_info,
    check_numerical_sanity,
    derive_sanity_columns,
    split_truncated,
    within_tolerance,
)
from codegenx.ai_service.metric_query.verify.staleness import (
    consistency_warning,
    contract_fingerprint,
    fingerprint_matches,
    permission_version_stale,
    semantic_bindings_stale,
)
from codegenx.ai_service.metric_query.verify.verify_service import VerificationOutcome, assess_result

__all__ = [
    "assess_result",
    "VerificationOutcome",
    "ABS_TOLERANCE",
    "REL_TOLERANCE",
    "SanityReport",
    "TruncationReport",
    "ClaimResult",
    "CLAIM_TYPES",
    "RATIO_OUTPUT_FORMATS",
    "COUNT_AGGREGATORS",
    "build_card_info",
    "build_column_aliases",
    "check_derived_rows",
    "check_numerical_sanity",
    "consistency_warning",
    "contract_fingerprint",
    "derive_sanity_columns",
    "fingerprint_matches",
    "permission_version_stale",
    "semantic_bindings_stale",
    "split_truncated",
    "verify_claims",
    "within_tolerance",
]
