"""语义层检索工具：让数据分析智能体按需查“数据地图”，而不是把全量 schema 塞进 prompt。

工具分工：
  - search_tables       粗召回：问题 -> 候选表卡
  - describe_table_card 精读：单表列卡/主键/注释
  - find_join_path      关系：两表之间的 JOIN 路径（带置信度）
  - search_metrics      指标口径
  - find_verified_queries 历史已验证问答（few-shot）

分层边界：本模块只做参数检查/转换（会话数据集锁定、clamp、表引用清洗）
与结果映射（DTO 文本 → ToolResult）；业务编排（schema 消解、回退重试、
未登记自愈提示）一律在 semantic.retrieval.retrieval_service，工具只调用。

数据源约定：**不向模型开放**——datasource/schema 只取会话 current_ds（目录配置对象），
未选择数据集直接返回提示，不回退白名单；语义层元数据来自 PostgreSQL semantic schema。
返回文本由检索 DTO 的 to_card / to_text / to_detail 方法产出。
"""

from __future__ import annotations

import asyncio
from typing import Any

from codegenx.ai_service.semantic.datasource import datasource_service
from codegenx.ai_service.semantic.retrieval import retrieval_service
from codegenx.ai_service.semantic.retrieval.dto import format_join_paths
from codegenx.ai_service.tools.base import BaseTool, ToolResult
from codegenx.ai_service.utils.config import config
from db.postgres.dataset_catalog import BizDatasetConfig, resolve
from shared import log


class SemanticTool(BaseTool):
    """语义层检索工具基类：观测类别 retrieval（trace 区分召回质量与工具执行）。"""

    @property
    def obs_category(self) -> str:
        return "retrieval"


class DatasetNotSelectedError(RuntimeError):
    """当前会话未选择业务数据集——语义层工具不可猜测数据源。"""


def _session_dataset(session_state: Any) -> BizDatasetConfig:
    """当前数据集只取 current_ds，不接受模型传参、不回退白名单。"""
    dataset = resolve(getattr(session_state, "current_ds", None))
    if dataset is None:
        raise DatasetNotSelectedError("请先选择业务数据集，再进行语义层检索或数据查询。")
    return dataset


def _clamp(value: Any, default: int, upper: int = 20) -> int:
    try:
        return max(1, min(int(value), upper))
    except (TypeError, ValueError):
        return default


async def _failure(exc: Exception) -> ToolResult:
    """把可自愈异常转成提示（未选数据集 / 数据源未登记）。"""
    message = str(exc)
    if isinstance(exc, DatasetNotSelectedError):
        return ToolResult(success=False, message=message, error_class="dataset_not_selected")
    if isinstance(exc, LookupError):
        try:
            known = [d["name"] for d in await datasource_service.list_enabled_datasources()]
        except Exception:
            known = []
        message = f"{message}；已注册数据源: {', '.join(known) or '无'}"
    return ToolResult(success=False, message=message)


class SearchTablesTool(SemanticTool):
    @property
    def name(self) -> str:
        return "search_tables"

    @property
    def label(self) -> str:
        return "data_analysis"

    @property
    def description(self) -> str:
        return (
            "在语义层检索候选表卡（混合向量+关键词）。用于把自然语言问题映射到表，"
            "返回表名、业务含义、粒度、主键、行数、标签和匹配分。"
            "不确定该用哪些表时先调用它；拿到表名后再用 describe_table_card 看列。"
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "自然语言问题或关键词，如“每个门店的月度销售额”"},
                "domain": {"type": "string", "description": "主题域过滤，如 销售/会员/库存，可省略"},
                "top_k": {"type": "integer", "description": "返回条数，默认 8，最大 20"},
            },
            "required": ["query"],
        }

    async def execute(
        self,
        params: dict,
        signal: asyncio.Event | None = None,
        session_state: Any = None,
    ) -> ToolResult:
        try:
            dataset = _session_dataset(session_state)
            rows = await retrieval_service.search_tables(
                params["query"],
                datasource=dataset.db,
                schema=dataset.schema,
                domain=(params.get("domain") or "").strip() or None,
                top_k=_clamp(params.get("top_k"), config.semantic.recall_top_k),
            )
        except Exception as exc:
            log.warning("search_tables 失败: {}", exc)
            return await _failure(exc)

        if not rows:
            return ToolResult(
                success=True,
                data="（未召回相关表。可换更贴近业务的同义词重试，或先确认语义层已采集）",
                render="未召回相关表",
            )
        text = "\n".join(r.to_card() for r in rows)
        # extras.tables：结构化表名（trace recalled_tables → 评测归因"SQL 错因召回缺表"）
        return ToolResult(
            success=True,
            data=text,
            render=f"召回 {len(rows)} 张表",
            extras={"tables": [r.qualified_name for r in rows]},
        )


class DescribeTableCardTool(SemanticTool):
    @property
    def name(self) -> str:
        return "describe_table_card"

    @property
    def label(self) -> str:
        return "data_analysis"

    @property
    def description(self) -> str:
        return (
            "读取语义层中的单表卡片：列清单、类型、主键、列注释、同义词、敏感字段标记。"
            "不访问业务库实时结构。表名不唯一时返回候选，需补充 schema 参数。"
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "table": {
                    "type": "string",
                    "description": "具体表名，可写 schema.table（如 car_biz.vehicle_stock）；不要传数据集/库名（如 business.car_biz）",
                },
                "schema": {"type": "string", "description": "schema 名，可省略"},
                "detail": {
                    "type": "string",
                    "enum": ["summary", "full"],
                    "description": "summary=仅表卡；full=含列清单（默认 full）",
                },
            },
            "required": ["table"],
        }

    async def execute(
        self,
        params: dict,
        signal: asyncio.Event | None = None,
        session_state: Any = None,
    ) -> ToolResult:
        try:
            dataset = _session_dataset(session_state)
            result = await retrieval_service.describe_table(
                dataset.db,
                dataset.schema,
                (params.get("table") or "").strip(),
                ref_schema=(params.get("schema") or "").strip() or None,
                detail=params.get("detail", "full"),
            )
        except Exception as exc:
            log.warning("describe_table_card 失败: {}", exc)
            return await _failure(exc)

        if result.ok:
            return ToolResult(success=True, data=result.text, render=result.render)
        return ToolResult(success=False, message=result.text)


class FindJoinPathTool(SemanticTool):
    @property
    def name(self) -> str:
        return "find_join_path"

    @property
    def label(self) -> str:
        return "data_analysis"

    @property
    def description(self) -> str:
        return (
            "查询两张表之间已登记的 JOIN 路径（外键/语义模型声明/推断边），返回连接列和置信度。"
            "生成多表 SQL 前必须用它确认连接键，不要自行猜测 JOIN 条件。"
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "from_table": {"type": "string", "description": "起始表，可写 schema.table"},
                "to_table": {"type": "string", "description": "目标表，可写 schema.table"},
                "max_hops": {"type": "integer", "description": "最大跳数，默认 3，最大 5"},
            },
            "required": ["from_table", "to_table"],
        }

    async def execute(
        self,
        params: dict,
        signal: asyncio.Event | None = None,
        session_state: Any = None,
    ) -> ToolResult:
        max_hops = min(_clamp(params.get("max_hops"), config.semantic.max_join_hops, upper=5), 5)
        try:
            dataset = _session_dataset(session_state)
            paths = await retrieval_service.find_join_path(
                dataset.db,
                params["from_table"],
                params["to_table"],
                default_schema=dataset.schema,
                max_hops=max_hops,
            )
        except Exception as exc:
            log.warning("find_join_path 失败: {}", exc)
            return await _failure(exc)

        return ToolResult(
            success=True,
            data=format_join_paths(paths),
            render=f"JOIN 路径 {len(paths)} 条",
        )


class SearchMetricsTool(SemanticTool):
    @property
    def name(self) -> str:
        return "search_metrics"

    @property
    def label(self) -> str:
        return "data_analysis"

    @property
    def description(self) -> str:
        return (
            "检索业务指标卡（名称/同义词/业务口径/表达式/可下钻维度）。"
            "当问题涉及业务指标口径（如销售额、转化率、客单价的定义与计算方式）时先调用它，"
            "确认指标的准确口径后再查询。"
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "指标名或业务问题，如“客单价怎么算”"},
                "top_k": {"type": "integer", "description": "返回条数，默认 5，最大 20"},
            },
            "required": ["query"],
        }

    async def execute(
        self,
        params: dict,
        signal: asyncio.Event | None = None,
        session_state: Any = None,
    ) -> ToolResult:
        try:
            dataset = _session_dataset(session_state)
            rows = await retrieval_service.search_metrics(
                params["query"],
                datasource=dataset.db,
                schema=dataset.schema,
                top_k=_clamp(params.get("top_k"), config.semantic.metric_top_k),
            )
        except Exception as exc:
            log.warning("search_metrics 失败: {}", exc)
            return await _failure(exc)

        if not rows:
            return ToolResult(success=True, data="（未登记相关指标口径）", render="未召回指标")
        text = "\n".join(r.to_card() for r in rows)
        return ToolResult(success=True, data=text, render=f"召回 {len(rows)} 个指标")


class FindVerifiedQueriesTool(SemanticTool):
    @property
    def name(self) -> str:
        return "find_verified_queries"

    @property
    def label(self) -> str:
        return "data_analysis"

    @property
    def description(self) -> str:
        return (
            "召回与当前问题相似的历史已验证问答（问题 + SQL）。"
            "用作写法参考（表/过滤/口径），不要照搬与当前问题无关的部分。"
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "当前自然语言问题"},
                "top_k": {"type": "integer", "description": "返回条数，默认 3，最大 10"},
            },
            "required": ["question"],
        }

    async def execute(
        self,
        params: dict,
        signal: asyncio.Event | None = None,
        session_state: Any = None,
    ) -> ToolResult:
        try:
            dataset = _session_dataset(session_state)
            rows = await retrieval_service.search_verified_queries(
                params["question"],
                datasource=dataset.db,
                top_k=_clamp(params.get("top_k"), config.semantic.verified_query_top_k, upper=10),
            )
        except Exception as exc:
            log.warning("find_verified_queries 失败: {}", exc)
            return await _failure(exc)

        if not rows:
            return ToolResult(success=True, data="（暂无相似的历史已验证问答）", render="无示例")
        text = "\n\n".join(r.to_text() for r in rows)
        return ToolResult(success=True, data=text, render=f"召回 {len(rows)} 条示例")
