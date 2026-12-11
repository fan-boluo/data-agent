"""采集写入：目标库 catalog 落 semantic schema 的幂等 upsert / 清理 / 向量写回。

全部走 ORM（AsyncSession 由采集 service 传入，本层不 commit）；
主元数据在一个事务内完成，向量写回由 service 单独短事务处理。
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from db.postgres.tables import semantic as m


async def upsert_datasource(db: AsyncSession, name: str) -> int:
    """按名幂等登记数据源行（身份与连接信息真源在 dataset_catalog，本表只作 FK 锚点）。"""
    stmt = (
        pg_insert(m.MetaDatasource)
        .values(name=name)
        .on_conflict_do_nothing(index_elements=["name"])
        .returning(m.MetaDatasource.id)
    )
    new_id = await db.scalar(stmt)
    if new_id is not None:
        return int(new_id)
    row = await db.execute(select(m.MetaDatasource.id).where(m.MetaDatasource.name == name))
    return int(row.scalar_one())


async def upsert_schema(db: AsyncSession, datasource_id: int, name: str, domain: str = "") -> int:
    """幂等登记 schema；domain 由目录配置驱动，配置变更重跑即同步。

    新 domain 非空则覆盖（配置真源更新生效），为空则保留库内原值
    （未配置 domain 的旧数据集不被清空）。domain 非人工标注，不沿用"只填空"策略。
    """
    excluded = pg_insert(m.MetaSchema).excluded
    stmt = (
        pg_insert(m.MetaSchema)
        .values(datasource_id=datasource_id, name=name, domain=domain)
        .on_conflict_do_update(
            index_elements=["datasource_id", "name"],
            set_={"domain": sa.case((excluded.domain != "", excluded.domain), else_=m.MetaSchema.domain)},
        )
        .returning(m.MetaSchema.id)
    )
    return int(await db.scalar(stmt))


async def upsert_table(
    db: AsyncSession,
    schema_id: int,
    name: str,
    comment: str,
    business_desc: str,
    primary_key: list[str],
    row_estimate: int,
    source_hash: str,
    status: str = "draft",
    embedding: list[float] | None = None,
) -> int:
    excluded = pg_insert(m.MetaTable).excluded
    stmt = (
        pg_insert(m.MetaTable)
        .values(
            schema_id=schema_id,
            name=name,
            comment=comment,
            business_desc=business_desc,
            primary_key=primary_key,
            row_estimate=row_estimate,
            source_hash=source_hash,
            status=status,
            embedding=embedding,
            updated_at=sa.func.now(),
        )
        .on_conflict_do_update(
            index_elements=["schema_id", "name"],
            set_={
                "comment": excluded.comment,
                "business_desc": sa.case(
                    (m.MetaTable.business_desc == "", excluded.business_desc),
                    else_=m.MetaTable.business_desc,
                ),
                "primary_key": excluded.primary_key,
                "row_estimate": excluded.row_estimate,
                "status": sa.case(
                    (m.MetaTable.status.in_(["verified", "deprecated"]), m.MetaTable.status),
                    else_=excluded.status,
                ),
                "source_hash": excluded.source_hash,
                "embedding": sa.case(
                    (excluded.embedding.is_(None), m.MetaTable.embedding),
                    else_=excluded.embedding,
                ),
                "updated_at": sa.func.now(),
            },
        )
        .returning(m.MetaTable.id)
    )
    return int(await db.scalar(stmt))


async def upsert_column(
    db: AsyncSession,
    table_id: int,
    name: str,
    ordinal: int,
    data_type: str,
    nullable: bool,
    comment: str,
    business_desc: str,
    synonyms: list[str],
    is_pii: bool,
    cardinality: int,
    sample_values: list[str] | None,
    embedding: list[float] | None = None,
) -> int:
    """upsert 列并返回 column_id；冲突时仅覆盖结构列，人工标注保留。"""
    excluded = pg_insert(m.MetaColumn).excluded
    stmt = (
        pg_insert(m.MetaColumn)
        .values(
            table_id=table_id,
            name=name,
            ordinal=ordinal,
            data_type=data_type,
            nullable=nullable,
            comment=comment,
            business_desc=business_desc,
            synonyms=synonyms,
            is_pii=is_pii,
            cardinality=cardinality,
            sample_values=sample_values,
            embedding=embedding,
            updated_at=sa.func.now(),
        )
        .on_conflict_do_update(
            index_elements=["table_id", "name"],
            # 仅覆盖结构列；人工标注（business_desc/synonyms/is_pii/cardinality/sample_values/embedding）保留
            set_={
                "ordinal": excluded.ordinal,
                "data_type": excluded.data_type,
                "nullable": excluded.nullable,
                "comment": excluded.comment,
                "updated_at": sa.func.now(),
            },
        )
    )
    return int((await db.scalars(stmt.returning(m.MetaColumn.id))).one())


async def ensure_pii_candidate(db: AsyncSession, column_id: int) -> None:
    """为敏感列生成 masked/hash 候选策略（默认 disabled，待管理员确认）。

    幂等：同列同主体已存在策略则不覆盖，避免重跑采集回退管理员决定。
    """
    stmt = (
        pg_insert(m.MetaColumnPolicy)
        .values(
            column_id=column_id,
            policy_type="masked",
            mask_rule="hash",
            subject_type="all",
            subject_id="",
            enabled=False,
        )
        .on_conflict_do_nothing(index_elements=["column_id", "subject_type", "subject_id"])
    )
    await db.execute(stmt)


async def prune_columns(db: AsyncSession, table_id: int, keep_names: list[str]) -> None:
    await db.execute(
        sa.delete(m.MetaColumn).where(m.MetaColumn.table_id == table_id, m.MetaColumn.name.notin_(keep_names))
    )


async def prune_tables(db: AsyncSession, schema_id: int, keep_names: list[str]) -> None:
    await db.execute(
        sa.delete(m.MetaTable).where(m.MetaTable.schema_id == schema_id, m.MetaTable.name.notin_(keep_names))
    )


async def list_table_hashes(db: AsyncSession, schema_id: int) -> dict[str, tuple[int, str]]:
    """增量采集判重：返回 {表名: (table_id, source_hash)}。"""
    rows = (
        await db.execute(
            select(m.MetaTable.name, m.MetaTable.id, m.MetaTable.source_hash).where(m.MetaTable.schema_id == schema_id)
        )
    ).all()
    return {r.name: (int(r.id), r.source_hash or "") for r in rows}


async def replace_fk_relations(
    db: AsyncSession, datasource_id: int, relations: list[dict[str, Any]], schemas: list[str] | None = None
) -> int:
    """全量替换 pg_constraint 来源的外键关系：先删后插（同一事务内），返回写入边数。

    FK 边固定 confidence=1.0 / verified=True，保证元数据快照能加载到。
    """
    del_stmt = sa.delete(m.MetaRelation).where(
        m.MetaRelation.datasource_id == datasource_id, m.MetaRelation.provenance == "pg_constraint"
    )
    if schemas:
        schema_table_ids = select(m.MetaTable.id).join(m.MetaSchema).where(m.MetaSchema.name.in_(schemas))
        del_stmt = del_stmt.where(m.MetaRelation.from_table_id.in_(schema_table_ids))
    await db.execute(del_stmt)

    count = 0
    for edge in relations:
        values = {
            "datasource_id": datasource_id,
            "from_table_id": edge["from_table_id"],
            "to_table_id": edge["to_table_id"],
            "from_columns": edge["from_columns"],
            "to_columns": edge["to_columns"],
            "rel_type": edge.get("rel_type") or "fk",
            "confidence": edge.get("confidence", 1.0),
            "provenance": edge.get("provenance") or "pg_constraint",
            "verified": edge.get("verified", True),
            "updated_at": sa.func.now(),
        }
        excluded = pg_insert(m.MetaRelation).excluded
        stmt = (
            pg_insert(m.MetaRelation)
            .values(**values)
            .on_conflict_do_update(
                index_elements=["from_table_id", "to_table_id", "rel_type", "provenance"],
                set_={
                    "from_columns": excluded.from_columns,
                    "to_columns": excluded.to_columns,
                    "confidence": excluded.confidence,
                    "verified": excluded.verified,
                    "updated_at": sa.func.now(),
                },
            )
        )
        await db.execute(stmt)
        count += 1
    return count


async def update_table_embedding(db: AsyncSession, table_id: int, embedding: list[float]) -> None:
    await db.execute(
        sa.update(m.MetaTable).where(m.MetaTable.id == table_id).values(embedding=embedding, updated_at=sa.func.now())
    )
