"""编译期取数口：门禁按名称定向访问语义层各表 service 与数据新鲜度探针，单次编译内缓存。

本模块是契约编译链路对外的唯一取数入口（门禁 / 公式渲染 / 三道闸白名单 / 新鲜度探测
全部经此），移出 contract 子包以明确它不属于契约编译本身。

取代原 semantic.load_meta 全量快照——gates 只按名称/用途向本 lookup 取所需卡片，
每个方法直连指标/列/关系/表 service 的定向读取，不做数据源全量搬运。

两种实现：
  - ServiceSemanticLookup：生产实现，背后是各表 service，带 per-compile 缓存，
    让两遍门禁（无权限 / 带权限）复用同一批取数，不重复查库。
  - StaticSemanticLookup：内存实现（由卡片列表构造），供门禁纯函数测试使用。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol

from codegenx.ai_service.semantic.semantic_meta import (
    ColumnCard,
    MetricCard,
    QueryWhitelist,
    RelationEdge,
    build_query_whitelist,
    match_columns,
    match_metrics,
)
from codegenx.ai_service.utils.config import config
from shared import log


class SemanticLookup(Protocol):
    """门禁消费的语义取数接口（异步，按名称定向）。"""

    datasource: str
    datasource_id: int

    async def match_metrics(self, name: str) -> list[MetricCard]: ...

    async def metric_names(self, *, verified_only: bool = False) -> list[str]: ...

    async def match_columns(self, name: str) -> list[ColumnCard]: ...

    async def column_names(self, role: str = "") -> list[str]: ...

    async def table_names(self) -> list[str]: ...

    async def table_schemas(self) -> dict[str, str]: ...

    async def primary_key(self, schema: str, table: str) -> list[str]: ...

    async def relations(self) -> list[RelationEdge]: ...

    async def query_whitelist(self) -> QueryWhitelist: ...

    async def table_freshness(self, tables: Sequence[tuple[str, str]]) -> dict[str, Any]: ...


class ServiceSemanticLookup:
    """生产实现：直连各表 service，per-compile 缓存。

    同一实例在编译期传给两遍门禁；每个方法首次调用查库、后续命中缓存，
    因此"确定参与表"与"带权限重跑"不会重复拉取同一份元数据。
    """

    def __init__(self, datasource_id: int, datasource: str) -> None:
        # 函数内 import：避免 metric_query 与 semantic 之间的模块级循环依赖
        from codegenx.ai_service.semantic import column_service, metric_service, relation_service

        self.datasource = datasource
        self.datasource_id = datasource_id
        self._metric_service = metric_service
        self._column_service = column_service
        self._relation_service = relation_service
        self._metrics: dict[str, list[MetricCard]] = {}
        self._columns: dict[str, list[ColumnCard]] = {}
        self._metric_names: dict[bool, list[str]] = {}
        self._column_names: dict[str, list[str]] = {}
        self._tables: list[str] | None = None
        self._schemas: dict[str, str] | None = None
        self._pks: dict[tuple[str, str], list[str]] = {}
        self._relations: list[RelationEdge] | None = None
        self._whitelist: QueryWhitelist | None = None
        self._freshness: dict[str, Any] | None = None

    async def match_metrics(self, name: str) -> list[MetricCard]:
        key = str(name or "").strip().lower()
        if key not in self._metrics:
            self._metrics[key] = await self._metric_service.match_cards(self.datasource_id, name)
        return self._metrics[key]

    async def metric_names(self, *, verified_only: bool = False) -> list[str]:
        if verified_only not in self._metric_names:
            self._metric_names[verified_only] = await self._metric_service.list_names(self.datasource_id, verified_only)
        return self._metric_names[verified_only]

    async def match_columns(self, name: str) -> list[ColumnCard]:
        key = str(name or "").strip().lower()
        if key not in self._columns:
            self._columns[key] = await self._column_service.match_cards(self.datasource_id, name)
        return self._columns[key]

    async def column_names(self, role: str = "") -> list[str]:
        if role not in self._column_names:
            self._column_names[role] = await self._column_service.list_names(self.datasource_id, role)
        return self._column_names[role]

    async def table_names(self) -> list[str]:
        if self._tables is None:
            self._tables = await self._column_service.list_table_names(self.datasource_id)
        return self._tables

    async def table_schemas(self) -> dict[str, str]:
        if self._schemas is None:
            self._schemas = await self._column_service.table_schemas(self.datasource_id)
        return self._schemas

    async def primary_key(self, schema: str, table: str) -> list[str]:
        key = (schema, table)
        if key not in self._pks:
            self._pks[key] = await self._column_service.primary_key(self.datasource_id, schema, table)
        return self._pks[key]

    async def relations(self) -> list[RelationEdge]:
        if self._relations is None:
            self._relations = await self._relation_service.verified_edges(self.datasource_id)
        return self._relations

    async def query_whitelist(self) -> QueryWhitelist:
        if self._whitelist is None:
            col_side = await self._column_service.query_whitelist(self.datasource_id)
            rel_side = await self._relation_service.query_whitelist(self.datasource_id)
            self._whitelist = col_side.merged(rel_side)
        return self._whitelist

    @staticmethod
    def _freshness_enabled() -> bool:
        return bool(config.qa.verify.enabled and config.qa.verify.freshness_enabled)

    async def table_freshness(self, tables: Sequence[tuple[str, str]]) -> dict[str, Any]:
        """G4 数据就绪探针：入参 [(schema, table)]，返回 {"schema.table": 最新批次时间}。

        开关关闭或无目标时返回空（不启用检查）。新鲜度 = 数据批次时间：按约定列名
        （update_time / etl_date 等，见 semantic.readiness.freshness）解析每张表的
        批次列并取 MAX。探测失败降级为空值，不阻断编译（纯增强门禁）。
        """
        targets = sorted({(str(schema), str(table)) for schema, table in tables if table})
        if not self._freshness_enabled() or not targets:
            return {}
        if self._freshness is None:
            from codegenx.ai_service.semantic import column_service  # 函数内 import 避免循环依赖
            from codegenx.ai_service.semantic.readiness import freshness as readiness_freshness

            self._freshness = {}
            try:
                columns = await column_service.freshness_columns(self.datasource_id, targets)
                # 契约数据源为 db.schema 全名；探针直连业务库，只取库名
                db_name = self.datasource.partition(".")[0]
                self._freshness = await readiness_freshness.probe_freshness(db_name, columns)
            except Exception as exc:  # noqa: BLE001 - 探测失败不阻断编译
                log.warning("metric-query freshness probe failed (ignored): {}", exc)
        return dict(self._freshness)


class StaticSemanticLookup:
    """内存实现：由卡片列表构造，供门禁纯函数测试。

    与生产实现同接口（异步方法），共享 semantic_meta 的纯函数匹配口径，
    因此 gates/formula 的测试无需改变判定逻辑，只是把构造容器换成 lookup。
    """

    def __init__(
        self,
        datasource: str,
        datasource_id: int,
        metrics: list[MetricCard] | None = None,
        columns: list[ColumnCard] | None = None,
        relations: list[RelationEdge] | None = None,
    ) -> None:
        self.datasource = datasource
        self.datasource_id = datasource_id
        self._metrics = list(metrics or [])
        self._columns = list(columns or [])
        self._relations = list(relations or [])

    async def match_metrics(self, name: str) -> list[MetricCard]:
        return match_metrics(self._metrics, name)

    async def metric_names(self, *, verified_only: bool = False) -> list[str]:
        return (
            [m.name for m in self._metrics if m.status == "verified"]
            if verified_only
            else [m.name for m in self._metrics]
        )

    async def match_columns(self, name: str) -> list[ColumnCard]:
        return match_columns(self._columns, name)

    async def column_names(self, role: str = "") -> list[str]:
        return sorted({c.name for c in self._columns if not role or c.role == role})

    async def table_names(self) -> list[str]:
        return [c.table for c in self._columns]

    async def table_schemas(self) -> dict[str, str]:
        return {c.table: c.schema for c in self._columns}

    async def primary_key(self, schema: str, table: str) -> list[str]:
        for c in self._columns:
            if c.schema == schema and c.table == table:
                return list(c.primary_key)
        return []

    async def relations(self) -> list[RelationEdge]:
        return self._relations

    async def query_whitelist(self) -> QueryWhitelist:
        return build_query_whitelist(self._columns, self._relations)

    async def table_freshness(self, tables: Sequence[tuple[str, str]]) -> dict[str, Any]:
        """静态实现不探测业务库：返回空表示不启用 G4 数据就绪检查。"""
        return {}
