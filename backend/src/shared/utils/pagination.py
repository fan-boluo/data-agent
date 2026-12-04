"""分页参数归一化、offset 计算与 PageData 组装，供各业务域复用。"""

from __future__ import annotations

from math import ceil

from shared.constants import DEFAULT_PAGE_NUM, DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from shared.schema.common import PageData


def normalize_page(page_num: int | None, page_size: int | None) -> tuple[int, int]:
    """页码至少为 1，页大小收敛到 [1, MAX_PAGE_SIZE]。"""
    return (
        max(int(page_num or DEFAULT_PAGE_NUM), 1),
        min(max(int(page_size or DEFAULT_PAGE_SIZE), 1), MAX_PAGE_SIZE),
    )


def page_offset(page_num: int, page_size: int) -> int:
    """由已归一化的页码换算 offset。"""
    return (page_num - 1) * page_size


def build_page[T](records: list[T], total_row: int, page_num: int, page_size: int) -> PageData[T]:
    """按总行数组装标准分页响应；空结果 totalPage 记为 0。"""
    total = int(total_row or 0)
    return PageData(
        records=records,
        page_number=page_num,
        page_size=page_size,
        total_page=ceil(total / page_size) if total else 0,
        total_row=total,
    )
