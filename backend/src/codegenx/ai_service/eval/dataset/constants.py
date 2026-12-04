"""题集 domain 专属常量。"""

# 版本快照复制的题目字段（id / dataset_id / updated_at 不复制）
VERSION_CASE_FIELDS = (
    "case_code",
    "question",
    "answer_type",
    "db_name",
    "difficulty",
    "domain",
    "biz_intention",
    "category",
    "knowledge_id",
    "business_tags",
    "tables_used",
    "split",
    "status",
    "sql_query",
    "sql_compare",
    "efficiency",
    "expected_result",
    "text_config",
)

# 版本 diff 比对字段：题面与判定口径（expected_result 由 sql_query 派生，不单独比对）
VERSION_DIFF_FIELDS = (
    "question",
    "answer_type",
    "difficulty",
    "tables_used",
    "sql_query",
    "text_config",
    "status",
)
