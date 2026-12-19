"""在线检索用例：名称型富读 + embedding 混合召回 + 语义上下文组装。

职责边界：
  - 只做“解析与召回”，不生成 SQL、不直接调用 LLM 生成答案；
  - embedding 失败/超时自动降级为关键词通道（不让向量服务拖垮分析主链路）；
  - 数据访问走本子包 retrieval_repo（简单查询走 ORM；向量检索 / 递归 CTE 保留裸 SQL）；
  - 出口一律 DTO（卡片文本由 DTO 的 to_card / to_text 方法产出）。
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from typing import Any

from codegenx.ai_service.semantic.retrieval import retrieval_repo
from codegenx.ai_service.semantic.retrieval.dto import (
    ColumnHit,
    JoinPath,
    MetricHit,
    TableHit,
    VerifiedQueryHit,
)
from codegenx.ai_service.utils.config import config
from shared import log

# embedding 属于共享基础设施（与记忆系统共用模型配置），此处只借用客户端


# ═══════════════════════════════════════════════════════════
# 名称型富读：工具/编译链路按数据源名称调用
# ═══════════════════════════════════════════════════════════


async def resolve_datasource(name: str | None = None) -> tuple[int, str]:
    return await retrieval_repo.resolve_datasource(name)


async def list_datasources() -> list[dict]:
    return await retrieval_repo.list_datasources()


async def get_table_cards(datasource: str | None, table: str, schema: str | None = None) -> list[TableHit]:
    return await retrieval_repo.get_table_cards(datasource, table, schema)


async def list_schema_tables(datasource: str | None, schema: str | None = None) -> list[TableHit]:
    return await retrieval_repo.list_schema_tables(datasource, schema)


async def get_columns(table_id: int) -> list[ColumnHit]:
    return await retrieval_repo.get_columns(table_id)


async def find_join_path(datasource: str | None, from_table: str, to_table: str, max_hops: int = 3) -> list[JoinPath]:
    return await retrieval_repo.find_join_path(datasource, from_table, to_table, max_hops=max_hops)


# ═══════════════════════════════════════════════════════════
# 混合召回
# ═══════════════════════════════════════════════════════════


async def _embed_query(text: str) -> list[float] | None:
    if not (text or "").strip():
        return None
    try:
        from codegenx.ai_service.llm.embedding import get_embedding_client

        return await asyncio.wait_for(
            get_embedding_client().embed_query(text),
            timeout=config.semantic.embed_timeout_seconds,
        )
    except Exception as exc:  # 网络/额度/超时均为可降级错误
        log.warning("语义层 embedding 失败，降级为关键词召回: {!r}", exc)
        return None


async def _with_keyword_fallback(
    call: Callable[..., Coroutine[Any, Any, list]],
    *args: Any,
    embedding: list[float] | None,
    **kwargs: Any,
) -> list:
    """先走混合检索；向量维度/扩展异常时退化为纯关键词检索一次。"""
    try:
        return await call(*args, embedding=embedding, **kwargs)
    except (LookupError, TypeError):
        raise
    except Exception as exc:
        if not embedding:
            raise
        log.warning("混合检索失败，退化为关键词检索: {}", exc)
        return await call(*args, embedding=None, **kwargs)


async def search_tables(
    query: str,
    *,
    datasource: str | None = None,
    schema: str | None = None,
    domain: str | None = None,
    top_k: int | None = None,
    embedding: list[float] | None = None,
) -> list[TableHit]:
    s = config.semantic
    emb = embedding if embedding is not None else await _embed_query(query)
    return await _with_keyword_fallback(
        retrieval_repo.search_tables,
        query,
        embedding=emb,
        datasource=datasource,
        schema=schema,
        domain=domain,
        top_k=top_k or s.recall_top_k,
        min_score=s.min_score,
        vector_weight=s.hybrid_vector_weight,
    )


async def search_metrics(
    query: str,
    *,
    datasource: str | None = None,
    schema: str | None = None,
    top_k: int | None = None,
    embedding: list[float] | None = None,
) -> list[MetricHit]:
    s = config.semantic
    emb = embedding if embedding is not None else await _embed_query(query)
    return await _with_keyword_fallback(
        retrieval_repo.search_metrics,
        query,
        embedding=emb,
        datasource=datasource,
        schema=schema,
        top_k=top_k or s.metric_top_k,
        min_score=s.min_score,
        vector_weight=s.hybrid_vector_weight,
    )


async def search_verified_queries(
    question: str,
    *,
    datasource: str | None = None,
    top_k: int | None = None,
    embedding: list[float] | None = None,
) -> list[VerifiedQueryHit]:
    s = config.semantic
    emb = embedding if embedding is not None else await _embed_query(question)
    return await _with_keyword_fallback(
        retrieval_repo.search_verified_queries,
        question,
        embedding=emb,
        datasource=datasource,
        top_k=top_k or s.verified_query_top_k,
        min_score=s.min_score,
        vector_weight=s.hybrid_vector_weight,
    )


async def build_context(question: str, datasource: str | None = None, schema: str | None = None) -> str:
    """组装注入 prompt 的语义上下文（表卡 + 指标卡 + 已验证示例）。

    空语义层/数据源未注册时返回占位文案，不抛异常——调用方是 prompt 组装链路，
    不能因为元数据缺失让整个分析请求失败。
    """
    s = config.semantic
    if not s.enabled:
        return ""

    emb = await _embed_query(question)
    try:
        tables, metrics, examples = await asyncio.gather(
            search_tables(question, datasource=datasource, schema=schema, embedding=emb),
            search_metrics(question, datasource=datasource, schema=schema, embedding=emb),
            search_verified_queries(question, datasource=datasource, embedding=emb),
        )
    except LookupError as exc:
        return f"（语义层不可用：{exc}）"
    except Exception as exc:
        log.warning("语义上下文组装失败: {}", exc)
        return "（语义层检索异常，已降级为无上下文）"

    parts: list[str] = []
    if tables:
        parts.append("相关表:\n" + "\n".join(t.to_card() for t in tables))
    if metrics:
        parts.append("相关指标:\n" + "\n".join(m.to_card() for m in metrics))
    if examples:
        parts.append("已验证示例:\n" + "\n".join(e.to_text() for e in examples))

    if not parts:
        return "（语义层未召回相关元数据；可调用 search_tables 换关键词重试）"

    text = "\n\n".join(parts)
    if len(text) > s.context_max_chars:
        text = text[: s.context_max_chars] + "\n...(语义上下文已截断)"
    return text
