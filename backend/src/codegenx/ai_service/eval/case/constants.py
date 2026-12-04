"""题目 domain 专属常量。"""

# 题目列表不回传 expected_result（行集 JSON 可能很大），详情接口另行取全量
CASE_LIST_FIELDS = (
    "id",
    "dataset_id",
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
    "text_config",
    "created_at",
    "updated_at",
)

# 与 docs/标准题集设计.md §2.8 通用 JSON Schema 一致（结构校验，语义校验见 ingest_check）
CASE_SCHEMA: dict = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "definitions": {
        "decimalRule": {
            "allOf": [
                {
                    "type": "object",
                    "required": ["mode"],
                    "properties": {
                        "mode": {"type": "string", "enum": ["exact", "round", "tolerance"]},
                        "places": {"type": "integer", "minimum": 0},
                        "tolerance": {"type": "number", "minimum": 0},
                    },
                },
                {
                    "if": {"properties": {"mode": {"const": "round"}}, "required": ["mode"]},
                    "then": {"required": ["places"]},
                },
            ]
        },
        "decimal": {
            "allOf": [
                {"$ref": "#/definitions/decimalRule"},
                {
                    "properties": {
                        "columns": {
                            "type": "object",
                            "additionalProperties": {"$ref": "#/definitions/decimalRule"},
                        }
                    }
                },
            ]
        },
        "orderByItem": {
            "type": "object",
            "required": ["name"],
            "properties": {
                "name": {"type": "string", "minLength": 1},
                "direction": {"type": "string", "enum": ["asc", "desc"]},
                "nulls": {"type": "string", "enum": ["first", "last"]},
            },
        },
        "compare": {
            "type": "object",
            "required": ["columns", "rows", "values"],
            "properties": {
                "columns": {
                    "type": "object",
                    "required": ["match_by"],
                    "properties": {
                        "match_by": {"type": "string", "enum": ["position", "name"]},
                        "allow_extra": {"type": "boolean"},
                    },
                },
                "rows": {
                    "type": "object",
                    "required": ["order_sensitive", "ignore_duplicates"],
                    "properties": {
                        "order_sensitive": {"type": "boolean"},
                        "ignore_duplicates": {"type": "boolean"},
                        "window": {"type": "integer", "minimum": 1},
                        "order_by": {
                            "type": "array",
                            "items": {"$ref": "#/definitions/orderByItem"},
                        },
                    },
                },
                "values": {
                    "type": "object",
                    "required": ["null_handling", "decimal"],
                    "properties": {
                        "null_handling": {"type": "string", "enum": ["strict", "coalesce", "any"]},
                        "ratio_columns": {
                            "type": "array",
                            "items": {"type": "string", "minLength": 1},
                            "uniqueItems": True,
                        },
                        "decimal": {"$ref": "#/definitions/decimal"},
                    },
                    "allOf": [
                        {
                            "if": {
                                "properties": {"ratio_columns": {"minItems": 1}},
                                "required": ["ratio_columns"],
                            },
                            "then": {"properties": {"decimal": {"required": ["columns"]}}},
                        }
                    ],
                },
            },
        },
        "expectedResult": {
            "type": "object",
            "required": ["columns", "rows", "row_count"],
            "properties": {
                "columns": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["name", "type"],
                        "properties": {
                            "name": {"type": "string", "minLength": 1},
                            "type": {
                                "type": "string",
                                "enum": [
                                    "integer",
                                    "number",
                                    "string",
                                    "boolean",
                                    "date",
                                    "timestamp",
                                    "time",
                                    "timestamptz",
                                    "interval",
                                    "json",
                                    "array",
                                ],
                            },
                        },
                    },
                },
                "rows": {"type": "array", "items": {"type": "array"}},
                "row_count": {"type": "integer", "minimum": 0},
            },
        },
    },
    "type": "array",
    "items": {
        "type": "object",
        "required": [
            "id",
            "answer_type",
            "db",
            "question",
            "difficulty",
            "category",
            "knowledge_id",
            "business_tags",
            "biz_intention",
            "domain",
            "tables_used",
        ],
        "properties": {
            "id": {"type": "string", "minLength": 1},
            "answer_type": {"type": "string", "enum": ["sql", "text"]},
            "db": {"type": "string", "minLength": 1},
            "question": {"type": "string", "minLength": 1},
            "difficulty": {"type": "string", "enum": ["easy", "medium", "hard"]},
            "category": {"type": "array", "items": {"type": "string"}, "uniqueItems": True},
            "knowledge_id": {"type": "array", "items": {"type": "string"}, "uniqueItems": True},
            "business_tags": {"type": "array", "items": {"type": "string"}, "uniqueItems": True},
            "biz_intention": {"type": "string", "minLength": 1},
            "domain": {"type": "string", "minLength": 1},
            "tables_used": {"type": "array", "items": {"type": "string"}, "uniqueItems": True},
            "sql": {
                "type": "object",
                "required": ["query", "compare"],
                "properties": {
                    "query": {"type": "string", "minLength": 1},
                    "efficiency": {"type": "boolean", "default": False},
                    "compare": {"$ref": "#/definitions/compare"},
                    "expected_result": {
                        "anyOf": [
                            {"$ref": "#/definitions/expectedResult"},
                            {"type": "null"},
                        ]
                    },
                },
            },
            "text": {
                "type": "object",
                "required": ["expectation", "must_mention"],
                "properties": {
                    "expectation": {"type": "array", "items": {"type": "string", "minLength": 1}, "minItems": 1},
                    "must_mention": {"type": "array", "items": {"type": "string", "minLength": 1}, "minItems": 1},
                    "must_not": {"type": "array", "items": {"type": "string", "minLength": 1}},
                },
            },
        },
        "allOf": [
            {
                "if": {"properties": {"answer_type": {"const": "sql"}}, "required": ["answer_type"]},
                "then": {"properties": {"tables_used": {"minItems": 1}, "category": {"minItems": 1}}},
            },
            {
                "if": {
                    "properties": {
                        "answer_type": {"const": "sql"},
                        "category": {"contains": {"const": "distinct"}},
                    },
                    "required": ["answer_type", "category"],
                },
                "then": {
                    "properties": {
                        "sql": {
                            "properties": {
                                "compare": {
                                    "properties": {"rows": {"properties": {"ignore_duplicates": {"const": False}}}}
                                }
                            }
                        }
                    }
                },
            },
            {
                "if": {
                    "properties": {
                        "answer_type": {"const": "sql"},
                        "category": {"contains": {"enum": ["sort_limit", "window_rank"]}},
                    },
                    "required": ["answer_type", "category"],
                },
                "then": {
                    "properties": {
                        "sql": {
                            "properties": {
                                "compare": {
                                    "properties": {"rows": {"properties": {"order_sensitive": {"const": True}}}}
                                }
                            }
                        }
                    }
                },
            },
            {
                "if": {
                    "properties": {
                        "sql": {
                            "properties": {
                                "compare": {"properties": {"columns": {"properties": {"allow_extra": {"const": True}}}}}
                            }
                        }
                    }
                },
                "then": {
                    "properties": {
                        "sql": {
                            "properties": {
                                "compare": {"properties": {"columns": {"properties": {"match_by": {"const": "name"}}}}}
                            }
                        }
                    }
                },
            },
        ],
        "oneOf": [
            {"properties": {"answer_type": {"const": "sql"}}, "required": ["sql"], "not": {"required": ["text"]}},
            {"properties": {"answer_type": {"const": "text"}}, "required": ["text"], "not": {"required": ["sql"]}},
        ],
    },
}
