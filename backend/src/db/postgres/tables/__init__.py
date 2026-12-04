"""PG 表结构声明：按 schema 分模块，单一 metadata 真源。

每个模块 = 一个 PG schema；alembic env.py 从这里聚合全部 metadata。
业务包只做查询与编排，不再各自声明表结构。
"""
