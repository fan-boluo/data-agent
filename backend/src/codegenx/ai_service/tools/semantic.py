"""语义层检索工具：让数据分析智能体按需查“数据地图”，而不是把全量 schema 塞进 prompt。

工具分工：
  - search_tables       粗召回：问题 -> 候选表卡
  - describe_table_card 精读：单表列卡/主键/注释
  - find_join_path      关系：两表之间的 JOIN 路径（带置信度）
  - search_metrics      指标口径
  - find_verified_queries 历史已验证问答（few-shot）

数据源约定：**不向模型开放**——datasource/schema 一律由会话 current_ds 经
dataset_catalog 拆出（缺失时回退白名单唯一项）；语义层元数据来自 PostgreSQL semantic schema。
返回文本由检索 DTO 的 to_card / to_text / to_detail 方法产出。
"""

from __future__ import annotations

import asyncio
from typing import Any

from codegenx.ai_service.semantic.retrieval import retrieval_service
from codegenx.ai_service.semantic.retrieval.dto import format_join_paths
from codegenx.ai_service.tools.base import BaseTool, ToolResult
from codegenx.ai_service.utils.config import config
from db.postgres.dataset_catalog import ds_parts, normalize_table
from shared import log


class SemanticTool(BaseTool):
    """语义层检索工具基类：观测类别 retrieval（trace 区分召回质量与工具执行）。"""

    @property
    def obs_category(self) -> str:
        return "retrieval"


def _session_dataset(session_state: Any) -> tuple[str | None, str | None]:
    """当前 (datasource, schema)——一律取会话 current_ds，不接受模型传参。

    缺失时取白名单首个（兼容未选择数据集的探索场景）；拆装统一走 dataset_catalog。
    """
    current = str(getattr(session_state, "current_ds", None) or "").strip()
    if not current:
        available = list(getattr(session_state, "available_ds", None) or [])
        if available:
            current = str(available[0]).strip()
    ds, schema = ds_parts(current)
    return (ds or None, schema or None)


def _clamp(value: Any, default: int, upper: int = 20) -> int:
    try:
        return max(1, min(int(value), upper))
    except (TypeError, ValueError):
        return default


async def _failure(exc: Exception) -> ToolResult:
    """把 LookupError 转成可自愈的提示（附带已注册数据源）。"""
    message = str(exc)
    if isinstance(exc, LookupError):
        try:
            known = [d["name"] for d in await retrieval_service.list_datasources()]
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
            datasource, schema = _session_dataset(session_state)
            rows = await retrieval_service.search_tables(
                params["query"],
                datasource=datasource,
                schema=schema,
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
                "table": {"type": "string", "description": "具体表名，可写 schema.table（如 car_biz.vehicle_stock）；不要传数据集/库名（如 business.car_biz）"},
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
        datasource, ds_schema = _session_dataset(session_state)
        ref_schema, table = normalize_table(
            (params.get("table") or "").strip(), datasource=datasource or ""
        )
        # datasource/schema 已由会话锁定：显式 schema 参数仅在本库内消歧，引用里的库名前缀只作剥离
        schema = (params.get("schema") or "").strip() or ref_schema or ds_schema

        try:
            cards = await retrieval_service.get_table_cards(datasource, table, schema)
            if not cards and schema:
                # schema 过滤查不到时放宽重试（数据源内表名通常唯一），避免误报"未登记"
                cards = await retrieval_service.get_table_cards(datasource, table, None)
            if not cards:
                # 引用可能是 schema/数据集名（如 business.car_biz / car_biz）而非表名：
                # 转成可自愈的提示，列出该数据集已登记的表
                for cand in (table, schema):
                    if not cand:
                        continue
                    schema_tables = await retrieval_service.list_schema_tables(datasource, cand)
                    if schema_tables:
                        names = "\n".join(
                            f"- {c.schema_name}.{c.name}：{(c.comment or c.business_desc or '').strip()[:40]}"
                            for c in schema_tables
                        )
                        return ToolResult(
                            success=False,
                            message=(
                                f"“{cand}”是数据源 {datasource} 下的 schema/数据集名，不是表名。"
                                f"该数据集已登记 {len(schema_tables)} 张表，请换用具体表名重试：\n{names}"
                            ),
                        )
                hint = f"{schema + '.' if schema else ''}{table}"
                return ToolResult(success=False, message=f"语义层未登记表 {hint}，请先用 search_tables 检索")
            if len(cards) > 1:
                names = ", ".join(f"{c.schema_name}.{c.name}" for c in cards)
                return ToolResult(
                    success=False,
                    message=f"表名不唯一，请补充 schema 参数。候选：{names}",
                )

            card = cards[0]
            if params.get("detail", "full") == "summary":
                text = card.to_card()
            else:
                columns = await retrieval_service.get_columns(card.id)
                text = card.to_detail(columns)
        except Exception as exc:
            log.warning("describe_table_card 失败: {}", exc)
            return await _failure(exc)

        return ToolResult(success=True, data=text, render=f"{card.schema_name}.{card.name}")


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
        datasource, ds_schema = _session_dataset(session_state)
        from_schema, from_name = normalize_table(params["from_table"], datasource=datasource or "")
        to_schema, to_name = normalize_table(params["to_table"], datasource=datasource or "")
        # 表引用未带 schema 时锁定到当前数据集 schema，避免召回同库其他 schema 的表
        from_schema = from_schema or ds_schema or ""
        to_schema = to_schema or ds_schema or ""
        from_ref = f"{from_schema}.{from_name}" if from_schema else from_name
        to_ref = f"{to_schema}.{to_name}" if to_schema else to_name
        try:
            paths = await retrieval_service.find_join_path(
                datasource,
                from_ref,
                to_ref,
                max_hops=max_hops,
            )
            if not paths and (from_schema or to_schema):
                # schema 过滤查不到时放宽为纯表名重试（兼容采集 schema 名与目录不一致）
                paths = await retrieval_service.find_join_path(
                    datasource, from_name, to_name, max_hops=max_hops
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
            datasource, schema = _session_dataset(session_state)
            rows = await retrieval_service.search_metrics(
                params["query"],
                datasource=datasource,
                schema=schema,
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
            datasource, _ = _session_dataset(session_state)
            rows = await retrieval_service.search_verified_queries(
                params["question"],
                datasource=datasource,
                top_k=_clamp(params.get("top_k"), config.semantic.verified_query_top_k, upper=10),
            )
        except Exception as exc:
            log.warning("find_verified_queries 失败: {}", exc)
            return await _failure(exc)

        if not rows:
            return ToolResult(success=True, data="（暂无相似的历史已验证问答）", render="无示例")
        text = "\n\n".join(r.to_text() for r in rows)
        return ToolResult(success=True, data=text, render=f"召回 {len(rows)} 条示例")
