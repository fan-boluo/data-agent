"""在线检索用例：名称型富读 + embedding 混合召回 + 语义上下文组装 + 表精读/JOIN 路径编排。

职责边界：
  - 只做“解析与召回”，不生成 SQL、不直接调用 LLM 生成答案；
  - embedding 失败/超时自动降级为关键词通道（不让向量服务拖垮分析主链路）；
  - 数据访问走本子包 retrieval_repo（向量检索 / 递归 CTE 保留裸 SQL）；
  - 数据源解析归 semantic.datasource 服务，本层只消费；
  - 工具层只做参数检查与结果映射，业务编排（schema 消解、回退重试、未登记自愈提示）
    内聚在本层（describe_table / find_join_path）；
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
    TableDetail,
    TableHit,
    VerifiedQueryHit,
)
from codegenx.ai_service.utils.config import config
from shared import log

# embedding 属于共享基础设施（与记忆系统共用模型配置），此处只借用客户端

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


# ═══════════════════════════════════════════════════════════
# 编排用例：表精读 / JOIN 路径（工具层只做参数检查与结果映射）
# ═══════════════════════════════════════════════════════════


def _table_parts(ref: str, datasource: str) -> tuple[str, str]:
    """表引用 → (schema, 表名)；首段为当前 datasource 时剥掉（datasource 不开放给模型）。"""
    parts = [p for p in str(ref or "").split(".") if p]
    if len(parts) >= 2 and datasource and parts[0] == datasource:
        parts = parts[1:]
    return (parts[0], parts[1]) if len(parts) == 2 else ("", parts[0] if parts else "")


async def describe_table(
    datasource: str | None,
    default_schema: str,
    table_ref: str,
    *,
    ref_schema: str | None = None,
    detail: str = "full",
) -> TableDetail:
    """单表精读用例：表引用解析 → 卡片/列卡组装 → 未登记自愈提示。

    schema 消解优先级：显式 schema 参数 > 引用内 schema 前缀 > 会话 default_schema；
    显式 schema 查不到时放宽为数据源内重试（表名通常唯一），避免误报“未登记”；
    引用实为 schema/数据集名（如 business.car_biz）时列出该数据集已登记表，转成可自愈提示。
    """
    ref_schema_part, table = _table_parts(table_ref, datasource or "")
    schema = (ref_schema or "").strip() or ref_schema_part or default_schema
    cards = await retrieval_repo.get_table_cards(datasource, table, schema)
    if not cards and schema:
        cards = await retrieval_repo.get_table_cards(datasource, table, None)
    if not cards:
        for cand in (table, schema):
            if not cand:
                continue
            schema_tables = await retrieval_repo.list_schema_tables(datasource, cand)
            if schema_tables:
                names = "\n".join(
                    f"- {c.schema_name}.{c.name}：{(c.comment or c.business_desc or '').strip()[:40]}"
                    for c in schema_tables
                )
                return TableDetail(
                    ok=False,
                    text=(
                        f"“{cand}”是数据源 {datasource} 下的 schema/数据集名，不是表名。"
                        f"该数据集已登记 {len(schema_tables)} 张表，请换用具体表名重试：\n{names}"
                    ),
                )
        hint = f"{schema + '.' if schema else ''}{table}"
        return TableDetail(ok=False, text=f"语义层未登记表 {hint}，请先用 search_tables 检索")
    if len(cards) > 1:
        names = ", ".join(f"{c.schema_name}.{c.name}" for c in cards)
        return TableDetail(ok=False, text=f"表名不唯一，请补充 schema 参数。候选：{names}")

    card = cards[0]
    text = card.to_card() if detail == "summary" else card.to_detail(await retrieval_repo.get_columns(card.id))
    return TableDetail(ok=True, text=text, render=f"{card.schema_name}.{card.name}")


async def find_join_path(
    datasource: str | None,
    from_table: str,
    to_table: str,
    *,
    default_schema: str = "",
    max_hops: int = 3,
) -> list[JoinPath]:
    """两表 JOIN 路径用例：引用解析 + 会话 schema 锁定 + 放宽重试。

    表引用未带 schema 时锁定 default_schema（会话当前数据集），避免召回同库其他 schema 的表；
    schema 过滤查不到时放宽为纯表名重试（兼容采集 schema 名与目录不一致）。
    """
    from_schema, from_name = _table_parts(from_table, datasource or "")
    to_schema, to_name = _table_parts(to_table, datasource or "")
    from_schema = from_schema or default_schema
    to_schema = to_schema or default_schema
    from_ref = f"{from_schema}.{from_name}" if from_schema else from_name
    to_ref = f"{to_schema}.{to_name}" if to_schema else to_name
    paths = await retrieval_repo.find_join_path(datasource, from_ref, to_ref, max_hops=max_hops)
    if not paths and (from_schema or to_schema):
        paths = await retrieval_repo.find_join_path(datasource, from_name, to_name, max_hops=max_hops)
    return paths
